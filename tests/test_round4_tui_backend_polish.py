"""Round 4 regression tests: TUI, backend, scoring, event_log, latency,
Bonjour, scenes_config, camera preset switching, and follows_you cues."""

from __future__ import annotations

import asyncio
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from diting import i18n, latency, macos_backend, mdns, scenes_config
from diting.cli import troubleshoot_cmd
from diting.companion.camera import CameraSessionDriver
from diting.environment import APBaseline
from diting.event_log import EventLogger
from diting.events import BonjourServiceLeftEvent, BonjourServiceSeenEvent, RoamEvent
from diting.mdns_txt_decoders import decode_txt_with_keys
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.threats import ThreatEngine
from diting.tui import app as tui_app
from diting.tui.scoring import _link_score


def test_event_logger_recovers_after_transient_rotation_oserror(monkeypatch, tmp_path: Path):
    log_path = tmp_path / "events.jsonl"
    logger = EventLogger.to_path(log_path, max_bytes=40, max_backups=2)

    orig_open = EventLogger._rotate_if_needed
    calls = {"n": 0}

    def flaky_open(path, mode=0o600):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("transient EACCES")
        from diting.paths import open_private_append
        return open_private_append(path, mode=mode)

    monkeypatch.setattr("diting.event_log.open_private_append", flaky_open)

    # First write exceeds max_bytes=40, triggering rotation whose reopen fails once.
    logger._emit({"ts": "2026-12-11T00:00:00Z", "type": "note", "msg": "a" * 50})
    assert logger._sink is None

    # Next write MUST recover by reopening log_path instead of staying dead.
    logger._emit({"ts": "2026-12-11T00:00:02Z", "type": "note", "msg": "recovered"})
    assert logger._sink is not None
    logger.close()
    # After close(), writes must not reopen the file.
    logger._emit({"ts": "2026-12-11T00:00:03Z", "type": "note", "msg": "after-close"})
    assert logger._sink is None
    assert orig_open is not None
    text = log_path.read_text(encoding="utf-8")
    assert "recovered" in text
    assert "after-close" not in text


def test_latency_wan_skipped_reason_caches_dns_reads(monkeypatch):
    calls = {"dns": 0}

    def fake_read_dns():
        calls["dns"] += 1
        return ["192.168.1.1"]

    monkeypatch.setattr(latency, "_read_dns_server_addresses", fake_read_dns)
    poller = latency.LatencyPoller(
        gateway_ip="192.168.1.1",
        dns_resolver=lambda gw: None,
    )
    poller.detect_initial_wan()
    assert calls["dns"] == 1
    # Repeated UI reads must hit the cached reason without re-querying DNS.
    for _ in range(10):
        assert poller.wan_skipped_reason == "dns_eq_gateway"
    assert calls["dns"] == 1


def test_link_score_isolates_6ghz_channel_load_from_24ghz():
    ts = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Office6E",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-55,
        noise_dbm=-95,
        tx_rate_mbps=1200.0,
        channel=5,
        channel_width_mhz=160,
        channel_band="6 GHz",
        phy_mode="802.11ax",
        security="WPA3",
        mcs_index=11,
        nss=2,
        timestamp=ts,
    )
    # 10 crowded 2.4 GHz APs on channel 5 must NOT penalize a 6 GHz channel 5 AP.
    crowded_24 = [
        ScanResult(
            ssid=f"Net{i}",
            bssid=f"11:22:33:44:55:{i:02x}",
            rssi_dbm=-70,
            noise_dbm=-95,
            channel=5,
            channel_width_mhz=20,
            channel_band="2.4 GHz",
            phy_mode=None,
            security="WPA2",
            timestamp=ts,
        )
        for i in range(10)
    ]
    res = _link_score(conn, crowded_24, baseline=conn)
    assert "busy channel" not in res.reasons
    assert "some channel sharing" not in res.reasons


def test_wifi_detail_renders_6ghz_band_spaced_labels_and_zh_samples():
    ts = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    ap = ScanResult(
        ssid="Corp6E",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-55,
        noise_dbm=-95,
        channel=5,
        channel_width_mhz=160,
        channel_band="6 GHz",
        phy_mode="802.11ax",
        security="WPA3",
        timestamp=ts,
        bss_station_count=7,
    )
    sibling = ScanResult(
        ssid="Corp6E",
        bssid="aa:bb:cc:dd:ee:02",
        rssi_dbm=-62,
        noise_dbm=-95,
        channel=37,
        channel_width_mhz=80,
        channel_band="6 GHz",
        phy_mode="802.11ax",
        security="WPA3",
        timestamp=ts,
    )
    modal = tui_app.WifiDetailScreen(
        scan=ap,
        connection=None,
        inv=NetworkInventory(),
        latest_scan=[ap, sibling],
    )
    prev = i18n.get_lang()
    try:
        i18n.set_lang("en")
        rendered = modal._render_body().plain
        assert "6G" in rendered
        # Label + value must have guaranteed spacing even when label >= 16 cells.
        assert "BSS station count  7" in rendered
        assert "aa:bb:cc:dd:ee:02  ch 37  ·  6G" in rendered
    finally:
        i18n.set_lang(prev)


def test_camera_driver_restarts_stream_when_preset_changes():
    opened: list[dict] = []

    class FakeStream:
        def __init__(self, kw):
            self.kw = kw
            self.closed = False

        def frames(self):
            while not self.closed:
                yield {"fmt": "jpeg", "w": 10, "h": 10, "data_b64": "AA=="}
                import time
                time.sleep(0.02)

        def close(self):
            self.closed = True

    class FakeSink:
        def __init__(self):
            self.batches = []

        def drain_commands(self):
            return self.batches.pop(0) if self.batches else []

        def send_frame(self, frame):
            return 200

    streams: list[FakeStream] = []

    def open_stream(**kw):
        opened.append(dict(kw))
        s = FakeStream(kw)
        streams.append(s)
        return s

    now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    exp = (now + timedelta(seconds=60)).isoformat()
    sink = FakeSink()
    sink.batches = [
        [{"cmd": "camera.start", "cmd_id": "c1", "exp": exp, "args": {"interval_s": 1.0, "width": 640, "height": 360, "quality": 0.45}}],
        [{"cmd": "camera.start", "cmd_id": "c2", "exp": exp, "args": {"interval_s": 0.2, "width": 1280, "height": 720, "quality": 0.7}}],
    ]
    drv = CameraSessionDriver(sink, open_stream=open_stream, now=lambda: now)
    drv.tick()
    assert len(opened) == 1
    assert opened[0]["interval_s"] == 1.0

    # Second camera.start with different preset args MUST close old stream and reopen!
    drv.tick()
    assert len(opened) == 2
    assert opened[1]["interval_s"] == 0.2
    assert streams[0].closed
    drv.stop("done")


def test_threats_follows_you_carries_non_secret_ble_cues():
    t0 = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    eng = ThreatEngine()
    eng.observe({
        "type": "ble_device_seen",
        "ts": t0.isoformat(),
        "familiarity": "first_time",
        "stable_id": "sid:ble:0123456789abcdef",
        "vendor": "Tile",
        "device_type": "Tile Tracker",
        "name": "Tile Mate",
    })
    eng.observe({
        "type": "network_change",
        "ts": (t0 + timedelta(minutes=10)).isoformat(),
        "previous_router_ip": "192.168.1.1",
        "new_router_ip": "10.0.0.1",
    })
    eng.observe({
        "type": "ble_device_seen",
        "ts": (t0 + timedelta(minutes=11)).isoformat(),
        "familiarity": "first_time",
        "stable_id": "sid:ble:0123456789abcdef",
    })
    threats = eng.collect(t0 + timedelta(minutes=12))
    assert len(threats) == 1
    assert threats[0].code == "follows_you"
    assert threats[0].detail["vendor"] == "Tile"
    assert threats[0].detail["device_type"] == "Tile Tracker"
    assert threats[0].detail["name"] == "Tile Mate"


def test_troubleshoot_slow_json_stays_english_in_zh():
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        conn = Connection(
            ssid="OldWiFi",
            bssid="aa:bb:cc:dd:ee:01",
            rssi_dbm=-55,
            noise_dbm=-90,
            tx_rate_mbps=144.0,
            channel=6,
            channel_width_mhz=20,
            channel_band="2.4 GHz",
            phy_mode="802.11ax",
            security="WPA2",
            mcs_index=7,
            nss=2,
            timestamp=datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc),
        )
        res = troubleshoot_cmd.diagnose_from_connection("slow", conn)
        assert any("2.4 GHz is narrow and crowded" in r for r in res["recommendations"])
    finally:
        i18n.set_lang(prev)


def test_macos_backend_default_router_skips_link_tokens(monkeypatch):
    monkeypatch.setattr(macos_backend._dynamic_store, "read_ipv4_and_router", lambda iface: (None, None))
    fake_out = (
        "Routing tables\n"
        "Internet:\n"
        "Destination        Gateway            Flags\n"
        "default            link#23            UCSIg utun4\n"
        "default            192.168.1.1        UGScg en0\n"
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout=fake_out, returncode=0),
    )
    assert macos_backend._get_default_router("en0") == "192.168.1.1"


def test_scenes_config_handles_directory_fail_soft(tmp_path: Path):
    # A directory path must return an empty registry without raising IsADirectoryError.
    reg = scenes_config.load_scenes_registry(tmp_path)
    assert reg.assignments == ()


def test_mdns_probe_does_not_resurrect_removed_service(monkeypatch):
    poller = mdns.BonjourPoller()
    poller._zc = object()

    class FakeInfo:
        server = "gone.local."
        port = 8009
        properties = {}

        def __init__(self, t, n):
            pass

        async def async_request(self, zc, timeout_ms):
            return True

        def parsed_addresses(self):
            return ["192.168.1.99"]

    monkeypatch.setattr(mdns, "AsyncServiceInfo", FakeInfo)
    # State does NOT contain the service (e.g. removed while probe was in flight).
    asyncio.run(poller._apply_callback("probe", "_googlecast._tcp.local.", "Gone._googlecast._tcp.local."))
    assert poller._state == {}
    assert poller.drain_transitions() == []


def test_bonjour_abstained_txt_key_remains_visible_in_raw_table():
    # `osxvers` with malformed non-numeric value abstains, while `model` decodes;
    # only `model` should be in consumed keys so `osxvers` stays visible in raw TXT.
    decoded, consumed = decode_txt_with_keys({"model": "Mac14,5", "osxvers": "not-a-number"})
    assert "model" in consumed
    assert "osxvers" not in consumed
    assert any("MacBook Pro" in val for _lbl, val in decoded)


def test_baseline_table_matches_default_spike_thresholds():
    row = APBaseline(
        bssid="aa:bb:cc:dd:ee:01",
        location="AP-1",
        mode="5G",
        samples=30,
        baseline_sigma=1.0,
        current_sigma=3.5,  # >= 3.0 and > 1.0 * 2.5 (was wrongly 'stable' at old 5.0/3.0)
        last_rssi=-55,
    )
    prev = i18n.get_lang()
    try:
        i18n.set_lang("en")
        rendered = tui_app._baseline_table([row]).plain
        assert "stirring" in rendered
    finally:
        i18n.set_lang(prev)


def test_bonjour_event_strip_localizes_category_in_zh():
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
        seen = BonjourServiceSeenEvent(
            timestamp=now,
            service_type="_raop._tcp.local.",
            name="HomePod",
            host="HomePod",
            category="AirPlay audio",
            vendor="Apple",
            addresses=("192.168.1.20",),
        )
        left = BonjourServiceLeftEvent(
            timestamp=now,
            service_type="_raop._tcp.local.",
            name="HomePod",
            host="HomePod",
            category="AirPlay audio",
            vendor="Apple",
            seen_for_seconds=30.0,
        )
        assert "AirPlay 音频" in tui_app._format_bonjour_service_seen_event(seen).plain
        assert "AirPlay 音频" in tui_app._format_bonjour_service_left_event(left).plain
    finally:
        i18n.set_lang(prev)


def test_wifi_detail_roam_history_uses_local_time():
    ts = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    ev = RoamEvent(
        timestamp=ts,
        previous_bssid="aa:bb:cc:dd:ee:01",
        previous_channel=36,
        new_bssid="aa:bb:cc:dd:ee:02",
        new_channel=149,
        previous_ssid="Corp",
        new_ssid="Corp",
    )
    assert tui_app._ev_ts(ev) == ts.astimezone().strftime("%H:%M:%S")
