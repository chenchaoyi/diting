"""Regression tests for Iteration 2 (`tui-analysis-i18n-polish`, v2.2.4)."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from diting import i18n, update
from diting.analysis import analyze, filter_since, parse_jsonl, render, render_markdown
from diting.cli import checkup_cmd, setup_cmd
from diting.mdns import BonjourDevice
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.sessions import SessionStore
from diting.tui.app import (
    CompanionScreen,
    DitingApp,
    _ble_section_header,
    _bonjour_by_host_rows,
    _bonjour_group_hosts,
    _help_content,
    _scan_line,
)
from diting.tui.scoring import _band_bucket, _channel_load, _current_channel_load, _recommended_channel


# ---------- 1. Bonjour by-host selection / lookup / sort reset ----------


def _make_bonjour(name: str, service_type: str, host: str, seconds_ago: int) -> BonjourDevice:
    ts = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
    return BonjourDevice(
        name=name,
        service_type=service_type,
        category="AirPlay" if "airplay" in service_type else "Printer",
        host=host,
        addresses=("192.168.1.50",),
        port=7000,
        vendor="Apple",
        txt={},
        first_seen=ts,
        last_seen=ts,
    )


def _make_stub_app() -> DitingApp:
    backend = SimpleNamespace(get_connection=lambda: None, scan=lambda: [])
    return DitingApp(backend, NetworkInventory())


def test_bonjour_by_host_selection_lookup_and_sort_toggle():
    app = _make_stub_app()
    d1 = _make_bonjour("Living Room._airplay._tcp.local.", "_airplay._tcp.local.", "appletv.local.", 30)
    d2 = _make_bonjour("Living Room._ipp._tcp.local.", "_ipp._tcp.local.", "appletv.local.", 5)
    d3 = _make_bonjour("Office._ipp._tcp.local.", "_ipp._tcp.local.", "printer.local.", 10)
    app._latest_mdns = [d1, d2, d3]
    app._bonjour_sort_mode = "by-host"
    app._bonjour_selected_key = None
    app._view_mode = "mdns"

    groups = _bonjour_group_hosts(app._latest_mdns)
    assert [h for h, _ in groups] == ["appletv", "printer"]
    assert app._bonjour_ordered_keys() == ["appletv", "printer"]

    # Lookup resolves freshest member of the host group (d2, 5s ago).
    assert app._bonjour_lookup("appletv") is d2
    assert app._bonjour_lookup("printer") is d3
    assert app._bonjour_lookup("nonexistent") is None

    # Selection + stale pruning keep normalized host keys intact in by-host mode.
    refreshed = []
    app._refresh_mdns_panel = lambda: refreshed.append(app._bonjour_selected_key)  # type: ignore[method-assign]
    app._bonjour_set_selected("printer")
    assert app._bonjour_selected_key == "printer"
    assert refreshed == ["printer"]

    # Toggling sort mode via `s` clears the old mode's key.
    app._build_subtitle = lambda: "sub"  # type: ignore[method-assign]
    app.action_cycle_sort()
    assert app._bonjour_sort_mode == "service"
    assert app._bonjour_selected_key is None


# ---------- 2. CompanionScreen lifecycle, timer cleanup & Wi-Fi join sync ----------


def test_companion_screen_toggle_camera_unmounted_and_error_clears_busy(monkeypatch):
    screen = CompanionScreen()
    # Stub state & helper grant that raises mid-flight while screen is unmounted.
    fake_state = SimpleNamespace(camera_enabled=False)
    monkeypatch.setattr("diting.companion.state.load_state", lambda: fake_state)

    def _boom():
        raise RuntimeError("helper boom")

    monkeypatch.setattr("diting.companion.runtime.enable_camera", _boom)

    async def _run():
        await screen.action_toggle_camera()

    asyncio.run(_run())
    assert screen._camera_busy is False
    # Calling _refresh while unmounted is a safe no-op (never raises NoMatches).
    screen._refresh()


def test_reload_companion_stops_timers_when_unpaired(monkeypatch):
    app = _make_stub_app()
    stopped: list[str] = []

    class _FakeTimer:
        def __init__(self, label: str) -> None:
            self.label = label

        def stop(self) -> None:
            stopped.append(self.label)

    app._companion_sink = object()
    app._familiarity_store = None
    app._event_logger = SimpleNamespace(set_observer=lambda _obs: None)
    app._companion_flush_timer = _FakeTimer("flush")
    app._camera_timer = _FakeTimer("camera")
    app._camera_driver = None
    app._build_subtitle = lambda: "sub"  # type: ignore[method-assign]

    monkeypatch.setattr("diting.companion.runtime.build_sink", lambda: None)
    app._reload_companion()

    assert app._companion_sink is None
    assert app._companion_flush_timer is None
    assert app._camera_timer is None
    assert stopped == ["flush", "camera"]


def test_render_associate_outcome_clears_joining_on_success():
    app = DitingApp.__new__(DitingApp)
    app._app_joining_to = ("OfficeNet", datetime.now().astimezone() + timedelta(seconds=10))
    synced = []
    notified = []
    app._sync_open_detail_modal = lambda: synced.append(True)  # type: ignore[method-assign]
    app.notify = lambda msg, **kw: notified.append((msg, kw.get("severity")))  # type: ignore[method-assign]

    res = SimpleNamespace(ok=True, keychain_saved=True, error_code=None, message="")
    app._render_associate_outcome("OfficeNet", res)

    assert app._app_joining_to is None
    assert synced == [True]
    assert notified and notified[0][1] == "information"


# ---------- 3. 6 GHz band classification & channel load ----------


def test_6ghz_band_bucket_load_and_scan_line():
    now = datetime.now(timezone.utc)
    ap_6g = ScanResult(
        ssid="Fast6E",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-55,
        noise_dbm=-92,
        channel=5,
        channel_band="6 GHz",
        channel_width_mhz=160,
        security="WPA3 Personal",
        phy_mode="802.11ax",
        timestamp=now,
    )
    ap_24g = ScanResult(
        ssid="Legacy24",
        bssid="aa:bb:cc:dd:ee:02",
        rssi_dbm=-60,
        noise_dbm=-92,
        channel=5,
        channel_band="2.4 GHz",
        channel_width_mhz=20,
        security="WPA2 Personal",
        phy_mode="802.11n",
        timestamp=now,
    )
    conn_6g = Connection(
        ssid="Fast6E",
        bssid="aa:bb:cc:dd:ee:99",
        rssi_dbm=-52,
        noise_dbm=-92,
        tx_rate_mbps=2400.0,
        channel=5,
        channel_width_mhz=160,
        channel_band="6 GHz",
        phy_mode="802.11ax",
        security="WPA3 Personal",
        mcs_index=None,
        nss=None,
        timestamp=now,
    )

    assert _band_bucket(ap_6g) == "6G"
    assert _band_bucket(ap_24g) == "2.4G"
    assert _band_bucket(conn_6g) == "6G"

    # Channel 5 load on 6G must NOT count the 2.4 GHz channel 5 AP.
    assert _current_channel_load([ap_6g, ap_24g], conn_6g) == 1
    assert _channel_load([ap_6g, ap_24g], 5, band="2.4G") == 1
    assert _recommended_channel([ap_6g], "6G") in {
        5, 21, 37, 53, 69, 85, 101, 117, 133, 149, 165, 181, 197, 213
    }

    line = _scan_line(ap_6g, None, NetworkInventory())
    assert "6G" in line.plain


# ---------- 4. CJK cell-width alignment ----------


def test_cjk_cell_width_helpers_in_zh():
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        # Redacted BSSID row uses cell-aware padding, so width column aligns with ASCII BSSID row.
        now = datetime.now(timezone.utc)
        redacted = ScanResult(
            ssid=None, bssid=None, rssi_dbm=-65, noise_dbm=None,
            channel=36, channel_band="5 GHz", channel_width_mhz=80,
            security=None, phy_mode=None, timestamp=now,
        )
        normal = ScanResult(
            ssid="TestNet", bssid="aa:bb:cc:dd:ee:ff", rssi_dbm=-65, noise_dbm=None,
            channel=36, channel_band="5 GHz", channel_width_mhz=80,
            security="WPA2", phy_mode="802.11ax", timestamp=now,
        )
        inv = NetworkInventory()
        r_plain = _scan_line(redacted, None, inv).plain
        n_plain = _scan_line(normal, None, inv).plain
        assert i18n.cell_len(r_plain) == i18n.cell_len(n_plain)

        # Bonjour by-host CJK folded services column never overflows target cell width.
        now = datetime.now(timezone.utc)
        devs = [
            BonjourDevice(
                name="客厅设备", service_type=f"_s{k}._tcp.local.",
                category=cat, host="living.local.",
                addresses=("192.168.1.9",), port=8000 + k,
                vendor="Apple", txt={}, first_seen=now, last_seen=now,
            )
            for k, cat in enumerate(["Printer", "Screen sharing", "File share", "AirPlay audio"])
        ]
        rows = _bonjour_by_host_rows(devs, now)
        assert len(rows) == 1
        assert "…" in rows[0][0].plain

        # BLE section header stays within requested terminal width in ZH.
        hdr = _ble_section_header("Nearby", 12, width=60)
        assert i18n.cell_len(hdr.plain) <= 60

        # Help content renders cleanly without literal markdown markers.
        help_body, help_footer = _help_content()
        assert "**" not in help_body.plain
        assert "**" not in help_footer.plain
    finally:
        i18n.set_lang(prev)


# ---------- 5. Analysis resilience & correctness ----------


def test_parse_jsonl_tolerates_truncated_utf8_tail(tmp_path: Path):
    p = tmp_path / "cut.jsonl"
    good = json.dumps({"type": "roam", "ts": "2026-05-08T00:01:00+00:00"}) + "\n"
    # Append a half-written 3-byte UTF-8 CJK character at EOF (as from SIGKILL).
    p.write_bytes(good.encode("utf-8") + b'{"type":"roam","ssid":"\xe4\xb8')
    events = parse_jsonl(p)
    assert len(events) == 1
    assert events[0]["type"] == "roam"


def test_analyze_normalizes_null_event_type_and_renders():
    events = [
        {"type": None, "ts": "2026-05-08T00:00:00+00:00"},
        {"ts": "2026-05-08T00:01:00+00:00"},
        {"type": "roam", "ts": "2026-05-08T00:02:00+00:00", "kind": "band_switch"},
    ]
    report = analyze(events)
    assert None not in report.counts_by_type
    assert report.counts_by_type["unknown"] == 2
    rendered = render(report)
    rendered_md = render_markdown(report)
    assert "unknown" in rendered
    assert "unknown" in rendered_md


def test_wan_only_loss_burst_does_not_trigger_stale_gateway():
    base = datetime(2026, 5, 8, 10, 0, 0, tzinfo=timezone.utc)
    events = [
        {"type": "roam", "ts": base.isoformat(), "kind": "inter_ap"},
        *[
            {
                "type": "loss_burst",
                "ts": (base + timedelta(minutes=i + 1)).isoformat(),
                "target": "wan",
                "target_ip": "1.1.1.1",
                "loss_pct": 80,
            }
            for i in range(6)
        ],
    ]
    report = analyze(events)
    assert report.loss_burst_count == 6
    assert report.router_loss_burst_count == 0
    assert "1.1.1.1" not in report.distinct_router_ips
    titles = [ins.title for ins in report.insights]
    assert not any("stale gateway" in s.lower() or "旧网关" in s for s in titles)


def test_timezone_heuristic_does_not_false_fire_on_58m20s_gap():
    base = datetime(2026, 5, 8, 10, 0, 0, tzinfo=timezone.utc)
    # 3500s == 58m20s — previously tripped the broken `3500 <= gap % 3600 <= 3500` branch.
    events = [
        {"type": "roam", "ts": base.isoformat(), "kind": "inter_ap"},
        {"type": "roam", "ts": (base + timedelta(seconds=3500)).isoformat(), "kind": "inter_ap"},
    ]
    report = analyze(events)
    titles = [ins.title for ins in report.insights]
    assert not any("timezone" in s.lower() or "时区" in s for s in titles)


def test_filter_since_preserves_pre_cutoff_session_meta_without_stretching_span():
    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    events = [
        {
            "type": "session_meta",
            "ts": "2026-05-21T08:00:00+00:00",
            "scene": "office",
            "scene_source": "cli",
            "monitors": {"wifi": {"active": True}},
        },
        {"type": "roam", "ts": "2026-05-21T11:45:00+00:00", "kind": "band_switch"},
    ]
    filtered = filter_since(events, timedelta(hours=1), now=now, preserve_session_meta=True)
    report = analyze(filtered, since=timedelta(hours=1))
    assert report.scenes == ("office",)
    assert report.scene_sources == {"office": "cli"}
    assert report.coverage is not None
    assert report.span_start == datetime(2026, 5, 21, 11, 45, 0, tzinfo=timezone.utc)


# ---------- 6. ZH i18n parity, ghproxy mirror & CLI flag forwarding ----------


def test_zh_checkup_and_setup_localization(capsys):
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        assert i18n.t("link") == "链路"
        assert i18n.t("Confirm") == "确认"
        assert "**" not in i18n.t("Active probing sends UDP packets to OTHER hosts on this network:")

        assert "ONVIF 设备发现" in checkup_cmd._localize_checkup_text("ONVIF WS-Discovery (Hikvision)")
        assert "摄像头厂商 OUI" in checkup_cmd._localize_checkup_text("camera vendor OUI (Hikvision)")
        assert "UPnP 摄像头特征" in checkup_cmd._localize_checkup_text("UPnP camera signature (IPC-HDW)")
        assert "摄像头主机名" in checkup_cmd._localize_checkup_text("camera hostname/Bonjour clue (ipcam)")
        assert "Bonjour 摄像头" in checkup_cmd._localize_checkup_text("Bonjour camera/stream service")
        assert "开放摄像头端口" in checkup_cmd._localize_checkup_text("camera ports open: 554 (RTSP)")
        assert "局域网不可用" in checkup_cmd._localize_checkup_text("LAN unavailable: socket error")
        assert "Wi-Fi 扫描不可用" in checkup_cmd._localize_checkup_text("Wi-Fi scan unavailable: timeout")

        setup_cmd._print_setup_human({"location": "granted", "bluetooth": "denied", "notifications": "authorized"})
        out = capsys.readouterr().out
        assert "定位服务" in out
        assert "蓝牙" in out
        assert "通知" in out
    finally:
        i18n.set_lang(prev)


def test_fetch_latest_tag_ghproxy_skips_direct_github_api(monkeypatch):
    seen_urls: list[str] = []

    class _FakeResp:
        def __init__(self, url: str) -> None:
            self._url = url

        def geturl(self) -> str:
            return "https://ghfast.top/https://github.com/chenchaoyi/diting/releases/tag/v2.2.4"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=10.0):
        seen_urls.append(req.full_url)
        if "api.github.com" in req.full_url:
            raise AssertionError("direct api.github.com must not be called when mirror=ghproxy")
        return _FakeResp(req.full_url)

    monkeypatch.setenv("DITING_INSTALL_MIRROR", "ghproxy")
    monkeypatch.setattr(update.urllib.request, "urlopen", _fake_urlopen)

    assert update.fetch_latest_tag() == "v2.2.4"
    assert seen_urls and all("api.github.com" not in u for u in seen_urls)


def test_global_flags_forward_to_stream_and_capture(monkeypatch, tmp_path: Path):
    cli_main_mod = importlib.import_module("diting.cli.main")
    captured_stream: dict = {}

    async def _fake_run_stream(args, **kw):
        captured_stream["args"] = list(args)
        captured_stream.update(kw)

    monkeypatch.setattr(cli_main_mod._sensors_cmd, "_run_stream", _fake_run_stream)
    monkeypatch.setattr(
        sys, "argv", ["diting", "--ble-presence-gate", "30s", "--notify", "stream", "--duration", "5s"]
    )
    cli_main_mod._dispatch()
    assert captured_stream["ble_presence_gate_s"] == 30.0
    assert captured_stream["notify_default"] is True
    assert captured_stream["args"] == ["--duration", "5s"]

    # capture start inherits --scene into SessionStore.build_argv()
    store = SessionStore(root=tmp_path)
    argv = store.build_argv(
        capture_path=tmp_path / "cap.jsonl",
        sensors="wifi,ble",
        duration="10m",
        scene="office",
    )
    assert "--scene" in argv
    assert argv[argv.index("--scene") + 1] == "office"
    assert argv.index("--scene") < argv.index("stream")
