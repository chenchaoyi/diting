"""Round 3 regression tests: LAN sweep overlap, Companion/WS hardening,
Insight/Threat dedupe, and daily-trend gap-fill guard."""

from __future__ import annotations

import asyncio
import http.client
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import lan
from diting.analysis.aggregators import _finalize_daily_trend
from diting.companion import runtime as comp_runtime
from diting.companion.camera import CameraSessionDriver
from diting.companion.lan_bridge import LanSnapshotThrottle, build_lan_snapshot_payload
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient, urllib_transport
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState
from diting.companion.ws_client import ws_wake_loop
from diting.insights import InsightEngine
from diting.models import Connection
from diting.threats import ThreatEngine


def test_lan_sweep_overlaps_ssdp_and_skips_rdns_for_named_hosts(monkeypatch):
    """SSDP M-SEARCH starts before ping sweep finishes, and rDNS skips
    hosts that already have a Bonjour name."""
    events: list[str] = []

    async def fake_sweep(hosts, *, concurrency=64, timeout_ms=200):
        events.append("sweep_start")
        await asyncio.sleep(0.05)
        events.append("sweep_end")
        return {"192.168.1.1": (True, 1.2, 64), "192.168.1.10": (True, 2.0, 64)}

    async def fake_ssdp(*, timeout_s=3.0):
        events.append(f"ssdp_start:{timeout_s}")
        await asyncio.sleep(0.02)
        events.append("ssdp_end")
        return {}

    async def fake_nbns(targets):
        return {}

    rdns_called: list[str] = []

    async def fake_rdns(ip, *, timeout_s=0.5):
        rdns_called.append(ip)
        return None

    monkeypatch.setattr(lan, "_detect_subnet", lambda ip: (["192.168.1.1", "192.168.1.10"], "192.168.1.0/24", 24, False))
    monkeypatch.setattr(lan, "_sweep", fake_sweep)
    monkeypatch.setattr(lan, "_read_arp_cache", lambda: [("192.168.1.1", "aa:bb:cc:dd:ee:01", "en0"), ("192.168.1.10", "aa:bb:cc:dd:ee:10", "en0")])
    monkeypatch.setattr(lan, "load_ouis_layered", lambda: ({}, {}, {}))
    monkeypatch.setattr(lan, "_reverse_dns", fake_rdns)
    import diting.lan_probes as lp
    monkeypatch.setattr(lp, "probe_ssdp", fake_ssdp)
    monkeypatch.setattr(lp, "probe_nbns", fake_nbns)

    bonjour = SimpleNamespace(
        _state={
            "svc1": SimpleNamespace(
                host="my-tv.local.",
                addresses=("192.168.1.10",),
                category="AirPlay",
                txt={},
            )
        },
        send_meta_query=lambda: events.append("mdns_meta"),
    )
    conn = Connection(
        ssid="TestWiFi",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-50,
        noise_dbm=-90,
        tx_rate_mbps=400.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2",
        mcs_index=9,
        nss=2,
        timestamp=datetime.now(timezone.utc),
        ip_address="192.168.1.5",
        router_ip="192.168.1.1",
        interface_mac="aa:bb:cc:dd:ee:05",
    )
    poller = lan.LANInventoryPoller(
        connection_provider=lambda: conn,
        bonjour_poller=bonjour,
        active_probe_enabled=True,
        upnp_fetch_enabled=False,
        ssdp_timeout_s=1.5,
    )

    asyncio.run(poller._do_sweep_and_emit())

    # SSDP overlapped with sweep and received the scaled timeout.
    assert "ssdp_start:1.5" in events
    assert events.index("ssdp_start:1.5") < events.index("sweep_end")
    assert "mdns_meta" in events
    # Host .10 already had Bonjour name so rDNS was skipped for it, only .1 queried.
    assert rdns_called == ["192.168.1.1"]


def test_camera_driver_stops_on_auth_401():
    audits: list[dict] = []

    class FakeStream:
        def __init__(self, frames):
            self._frames = frames
            self.closed = False

        def frames(self):
            yield from self._frames

        def close(self):
            self.closed = True

    class FakeSink:
        def __init__(self, status=401):
            self.status = status
            self.sent = 0

        def drain_commands(self):
            return []

        def send_frame(self, frame):
            self.sent += 1
            return self.status

        def offer_audit(self, payload):
            audits.append(payload)

    stream_auth = FakeStream([
        {"fmt": "jpeg", "w": 10, "h": 10, "data_b64": "AA=="},
        {"fmt": "jpeg", "w": 10, "h": 10, "data_b64": "BB=="},
    ])
    sink_401 = FakeSink(401)
    drv = CameraSessionDriver(sink_401, open_stream=lambda **kw: stream_auth)
    now = datetime.now(timezone.utc)
    drv._start(now, {})
    pump = drv._pump
    if pump is not None:
        pump.join(timeout=2.0)
    assert not drv.active
    assert stream_auth.closed
    assert sink_401.sent == 1
    assert any(a.get("detail", {}).get("reason") == "auth rejected" for a in audits)


def test_relay_client_catches_http_exception_and_flags_media_401(monkeypatch):
    def boom(*args, **kwargs):
        raise http.client.RemoteDisconnected("closed")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert urllib_transport("https://relay.example/v1/channel/c", {}, b"{}") == 0

    rc = RelayClient(
        "https://relay.example",
        "chan",
        "tok",
        transport=lambda u, h, b: 401,
    )
    assert not rc.auth_rejected
    assert rc.post_media({"v": 3}) == 401
    assert rc.auth_rejected


def test_ws_wake_loop_resets_backoff_after_stable_error_session(monkeypatch):
    """If a WebSocket stays up past stable_session_s and then fails with an
    exception (e.g. pong timeout), backoff resets to min_backoff_s."""
    sleeps: list[float] = []
    calls = 0

    async def fake_run_ws_session(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("initial blip")
        if calls == 2:
            # Pretend the session ran for 60s before failing.
            fake_clock[0] += 60.0
            raise TimeoutError("pong timeout")
        raise asyncio.CancelledError

    fake_clock = [100.0]
    monkeypatch.setattr("diting.companion.ws_client.run_ws_session", fake_run_ws_session)
    monkeypatch.setattr(time, "monotonic", lambda: fake_clock[0])

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            ws_wake_loop(
                "wss://relay.example/v1/channel/c/ws",
                {},
                lambda msg: None,
                min_backoff_s=2.0,
                max_backoff_s=60.0,
                stable_session_s=15.0,
            )
        )

    # First blip slept 2.0s (doubling backoff to 4.0s); second ran 60s (>=15s)
    # and errored, so backoff reset back to 2.0s instead of sleeping 4.0s!
    assert sleeps == [2.0, 2.0]


def test_companion_sink_survives_corrupt_disk_sync_and_closes_on_unpair(tmp_path: Path):
    state_path = tmp_path / "companion.json"
    st = PairingState.generate(relay_url="https://relay.example")
    st.save(state_path)
    rc = RelayClient(st.relay_url, st.channel, st.relay_token(), transport=lambda u, h, b: 200)
    sink = CompanionSink(st, rc, PushPolicy(), state_path=state_path)

    # Corrupt rewrite on disk must not crash is_unpaired() / refresh_camera_enabled().
    state_path.write_text("{corrupt", encoding="utf-8")
    assert not sink.is_unpaired()

    # External unpair (file deleted) marks unpaired and closes client.
    state_path.unlink()
    assert sink.is_unpaired()
    assert rc._closed


def test_enable_camera_revalidates_channel_after_camsnap(monkeypatch, tmp_path: Path):
    state_path = tmp_path / "companion.json"
    st = PairingState.generate(relay_url="https://relay.example")
    st.save(state_path)

    def fake_camsnap(binary, **_kw):
        # User unpaired in another terminal while macOS camera prompt was open.
        state_path.unlink()
        return {"w": 100, "h": 100, "b64": "AA=="}, "ok"

    monkeypatch.setattr("diting._helper.find_helper", lambda: Path("/bin/true"))
    monkeypatch.setattr("diting._helper.camsnap", fake_camsnap)

    ok, status, frame = comp_runtime.enable_camera(state_path)
    assert not ok
    assert status == "not_paired"
    assert frame is None
    assert not state_path.exists()


def test_lan_bridge_prioritizes_self_and_gateway_and_digests_ssid():
    hosts = [
        SimpleNamespace(ip=f"10.0.0.{i}", mac=f"00:11:22:33:44:{i:02x}", is_self=False, is_gateway=False)
        for i in range(10, 80)
    ]
    hosts.append(SimpleNamespace(ip="10.0.0.1", mac="00:11:22:33:44:01", is_self=False, is_gateway=True))
    hosts.append(SimpleNamespace(ip="10.0.0.99", mac="00:11:22:33:44:99", is_self=True, is_gateway=False))

    p1 = build_lan_snapshot_payload(hosts, subnet="10.0.0.0/24", gateway_ip="10.0.0.1", ssid="HomeA", max_hosts=10)
    ips = [h["ip"] for h in p1["hosts"]]
    assert len(ips) == 10
    assert ips[0] == "10.0.0.99"
    assert ips[1] == "10.0.0.1"

    p2 = build_lan_snapshot_payload(hosts, subnet="10.0.0.0/24", gateway_ip="10.0.0.1", ssid="HomeB", max_hosts=10)
    assert LanSnapshotThrottle._digest(p1) != LanSnapshotThrottle._digest(p2)


def test_insight_engine_no_stale_refire_and_network_change_grace():
    t0 = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    eng = InsightEngine(window_s=600, cooldown_s=300)

    # Single loss burst at t0 fires once at t0, must NOT re-fire at t0+305s
    # when no new loss burst happened even though t0 is still within 600s.
    eng.observe({"type": "loss_burst", "ts": t0.isoformat(), "loss_pct": 25.0})
    assert [e.code for e in eng.collect(t0)] == ["loss_observed"]
    assert eng.collect(t0 + timedelta(seconds=305)) == []

    # A genuinely new loss burst after cooldown DOES fire.
    eng.observe({"type": "loss_burst", "ts": (t0 + timedelta(seconds=310)).isoformat(), "loss_pct": 30.0})
    assert [e.code for e in eng.collect(t0 + timedelta(seconds=315))] == ["loss_observed"]

    # Network change suppresses new_device_cluster for 30s.
    t_net = t0 + timedelta(seconds=400)
    eng.observe({"type": "network_change", "ts": t_net.isoformat()})
    for i in range(4):
        eng.observe({
            "type": "lan_host_seen",
            "ts": (t_net + timedelta(seconds=5 + i)).isoformat(),
            "familiarity": "first_time",
        })
    assert "new_device_cluster" not in [e.code for e in eng.collect(t_net + timedelta(seconds=15))]


def test_threat_engine_rejects_blank_ssid_and_lru_refreshes_devices():
    t0 = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    eng = ThreatEngine()
    eng.observe({"type": "link_state", "state": "associated", "ssid": "   ", "bssid": "aa:bb:cc:dd:ee:01", "vendor": "Apple", "security": "WPA2"})
    eng.observe({"type": "link_state", "state": "associated", "ssid": "   ", "bssid": "aa:bb:cc:dd:ee:02", "vendor": "Cisco", "security": "None"})
    assert eng.collect(t0) == []

    # LRU refresh moves re-observed device to the tail of _device_epochs.
    eng._track_device("dev-a")
    eng._track_device("dev-b")
    eng._track_device("dev-a")
    assert list(eng._device_epochs.keys()) == ["dev-b", "dev-a"]


def test_daily_trend_caps_corrupt_epoch_span():
    # A corrupt 1970-01-01 event alongside 2026-12-11 must not allocate 20,000+ rows.
    out = _finalize_daily_trend({"1970-01-01": 1, "2026-12-11": 5})
    assert [d.date for d in out] == ["1970-01-01", "2026-12-11"]
    assert len(out) == 2
