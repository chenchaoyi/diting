"""Wave 10 regression tests — TUI P0 network-change fix, resize layout,
pause transition draining, gateway_audit SSRF, formatters consistency,
CompanionScreen --no-companion, mDNS probe fairness, and MiBeacon 0x1019."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from diting import ble, gateway_audit, mdns
from diting.decoders import mibeacon
from diting.familiarity import FamiliarityStore
from diting.latency import LatencyAggregate
from diting.models import Connection, ScanResult
from diting.tui import app as tui_app
from diting.tui.detail_modals import BonjourDetailScreen
from diting.tui.formatters import (
    _channel_hint,
    _health_line,
    _link_target_text,
    _presence_age_text,
)
from diting.tui.info_modals import CompanionScreen
from diting.tui.scoring import _link_score


# ---------- P0 #1: _fire_network_change uses _familiarity_store + EventsPanel ----------

def test_fire_network_change_uses_familiarity_store_and_appends_to_events_panel(
    tmp_path: Path,
) -> None:
    """DitingApp._fire_network_change() must use self._familiarity_store
    (not nonexistent _familiarity) and append NetworkChangeEvent to #roam."""
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    app = tui_app.DitingApp(
        backend=SimpleNamespace(),
        inv={},
        enable_mdns=False,
        enable_lan=False,
    )
    app._familiarity_store = FamiliarityStore(tmp_path / "fam.json")
    app._latest_connection = Connection(
        ssid="OfficeWiFi",
        bssid="aa:bb:cc:dd:ee:02",
        rssi_dbm=-52,
        noise_dbm=-92,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        tx_rate_mbps=860.0,
        mcs_index=None,
        nss=None,
        security="WPA2 Enterprise",
        ip_address="10.0.0.5",
        router_ip="10.0.0.1",
        timestamp=t0,
    )
    app._latest_ble = [
        ble.BLEDevice(
            identifier="tracker-1",
            name="Test Tracker",
            rssi_dbm=-50,
            rssi_smooth=-50,
            vendor="Apple",
            vendor_id=0x004C,
            services=(),
            is_connectable=False,
            first_seen=t0,
            last_seen=t0,
            ad_count=1,
            type="AirTag",
            device_class="Tracker",
            manufacturer_hex="4c00121910" + "aa" * 24,
        ),
    ]

    appended: list[object] = []

    class _FakeEventsPanel:
        def append_event(self, ev, _inv):
            appended.append(ev)

    observed: list[list[dict]] = []
    app._threat_engine = SimpleNamespace(
        observe_active_ble=lambda payloads: observed.append(list(payloads)),
    )
    app.query_one = lambda sel, cls=None: _FakeEventsPanel()  # type: ignore[method-assign]

    app._fire_network_change(
        previous_router_ip="192.168.1.1",
        new_router_ip="10.0.0.1",
        previous_ssid="HomeWiFi",
        previous_bssid="aa:bb:cc:dd:ee:01",
    )

    assert len(appended) == 1
    assert len(observed) == 1
    assert observed[0][0]["identifier"] == "tracker-1"
    assert "familiarity" in observed[0][0]


# ---------- P1 #2: gateway_audit SSRF & SOAP XML escaping ----------

def test_gateway_audit_blocks_imds_credentials_and_cross_host_ssdp_or_control_url() -> None:
    assert gateway_audit.is_lan_http_url("http://192.168.1.1:1900/root.xml") is True
    assert gateway_audit.is_lan_http_url("http://169.254.169.254/latest/meta-data/") is False
    assert gateway_audit.is_lan_http_url("http://user:pass@192.168.1.1:1900/root.xml") is False
    assert (
        gateway_audit.is_lan_http_url(
            "http://192.168.1.50:1900/root.xml", expected_ip="192.168.1.1",
        )
        is False
    )

    ssdp_imds = (
        "HTTP/1.1 200 OK\r\n"
        "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n"
        "LOCATION: http://169.254.169.254/latest/meta-data/\r\n\r\n"
    )
    assert gateway_audit.parse_ssdp_igd_location(ssdp_imds) is None

    ssdp_cross = (
        "HTTP/1.1 200 OK\r\n"
        "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n"
        "LOCATION: http://192.168.1.99:5000/root.xml\r\n\r\n"
    )
    assert (
        gateway_audit.parse_ssdp_igd_location(ssdp_cross, expected_ip="192.168.1.1")
        is None
    )

    evil_xml = (
        '<?xml version="1.0"?><root><device><serviceList><service>'
        "<serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>"
        "<controlURL>http://192.168.1.99:8080/ctl/IPConn</controlURL>"
        "</service></serviceList></device></root>"
    )
    assert (
        gateway_audit.parse_igd_control_url(
            evil_xml,
            "http://192.168.1.1:1900/root.xml",
            expected_ip="192.168.1.1",
        )
        is None
    )

    soap = gateway_audit.build_upnp_port_mapping_soap('urn:bad" attr="x', 0).decode()
    assert '&quot;' in soap or "'urn:bad\" attr=\"x'" in soap


# ---------- P1 #3: DitingApp._on_resize toggles -short-screen ----------

def test_app_resize_toggles_short_screen_class_dynamically() -> None:
    class _FakeBackend:
        def get_connection(self):
            return None

        def get_scan_results(self):
            return []

        def permission_state(self):
            return None

    async def _run():
        app = tui_app.DitingApp(
            backend=_FakeBackend(),
            inv={},
            enable_mdns=False,
            enable_lan=False,
        )
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert app.screen_stack[0].has_class("-short-screen") is True
            await pilot.resize_terminal(120, 45)
            await pilot.pause()
            assert app.screen_stack[0].has_class("-short-screen") is False
            await pilot.resize_terminal(80, 24)
            await pilot.pause()
            assert app.screen_stack[0].has_class("-short-screen") is True

    asyncio.run(_run())


# ---------- P1 #4: Pollers bound _pending_transitions ----------

def test_pollers_bound_pending_transitions_queue() -> None:
    from diting import lan

    ble_poller = ble.BLEPoller("/fake/helper")
    mdns_poller = mdns.BonjourPoller()
    lan_poller = lan.LANInventoryPoller(connection_provider=lambda: None)
    assert ble_poller._pending_transitions.maxlen == 2000
    assert mdns_poller._pending_transitions.maxlen == 2000
    assert lan_poller._pending_transitions.maxlen == 2000


# ---------- P1 #5 / #6 / #7 / #8 / P2 #16: Formatters & CompanionScreen ----------

def test_presence_age_text_tolerates_naive_iso_timestamp() -> None:
    now = datetime(2026, 6, 1, 12, 1, 0, tzinfo=timezone.utc)
    out = _presence_age_text("2026-06-01T12:00:00", now)
    assert out  # no TypeError; formatted relative age returned


def test_companion_screen_honors_no_companion_env(
    tmp_path: Path, monkeypatch,
) -> None:
    from diting.companion import runtime as cruntime
    from diting.companion import state as cstate

    state_file = tmp_path / "diting-companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))
    monkeypatch.setenv("DITING_COMPANION", "0")
    st = cstate.PairingState.generate("https://relay.example.com")
    st.save(state_file)

    remote_calls: list[object] = []
    monkeypatch.setattr(
        cruntime, "delete_remote_channel", lambda s: remote_calls.append(s),
    )

    class _BoundCompanion(CompanionScreen):
        def __init__(self, fake_app):
            super().__init__()
            self._fake_app = fake_app

        @property
        def app(self):  # type: ignore[override]
            return self._fake_app

    fake_app = SimpleNamespace(
        run_worker=lambda *a, **k: remote_calls.append("worker"),
        _reload_companion=lambda: None,
        pop_screen=lambda: None,
    )
    screen = _BoundCompanion(fake_app)
    screen._refresh = lambda: None  # type: ignore[method-assign]
    screen.call_after_refresh = lambda *a, **k: None  # type: ignore[method-assign]
    screen.action_unpair()
    screen.action_unpair()
    assert remote_calls == []
    assert not state_file.exists()


def test_wan_unreachable_not_duplicated() -> None:
    agg = LatencyAggregate(
        target="wan", target_ip="1.1.1.1", rtt_ms=None,
        loss_pct=100.0, jitter_ms=None, sample_count=5,
    )
    plain = _link_target_text("WAN", agg).plain
    assert plain in ("WAN unreachable", "WAN 不可达")
    assert "WAN WAN" not in plain


def test_health_line_and_link_score_boundaries_align() -> None:
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)

    def _mk(rssi: int) -> Connection:
        return Connection(
            ssid="net", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=rssi, noise_dbm=-95,
            channel=36, channel_width_mhz=80, channel_band="5 GHz",
            phy_mode="802.11ax", tx_rate_mbps=400.0, mcs_index=None, nss=None,
            security="WPA2 Personal",
            ip_address="192.168.1.2", router_ip="192.168.1.1", timestamp=t0,
        )

    # -67 dBm -> good signal in both (no warning in _health_line)
    c67 = _mk(-67)
    assert "good signal" in _link_score(c67, [], baseline=c67).reasons
    assert "Looks OK" in _health_line([], c67).plain or "看起来正常" in _health_line([], c67).plain

    # -68 dBm and -75 dBm -> usable signal in both
    for rssi in (-68, -75):
        c = _mk(rssi)
        assert "usable signal" in _link_score(c, [], baseline=c).reasons
        txt = _health_line([], c).plain
        assert f"usable signal {rssi} dBm" in txt or f"信号可用 {rssi} dBm" in txt

    # -76 dBm -> weak signal in both
    c76 = _mk(-76)
    assert "weak signal" in _link_score(c76, [], baseline=c76).reasons
    txt76 = _health_line([], c76).plain
    assert "weak signal -76 dBm" in txt76 or "信号偏弱 -76 dBm" in txt76


def test_channel_hint_is_band_aware() -> None:
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    # Channel 1 on 6 GHz must NOT hide "(no AP heard)" for 2.4 GHz channel 1.
    ap_6g = ScanResult(
        ssid="six", bssid="aa:bb:cc:dd:ee:06", rssi_dbm=-50, noise_dbm=-92,
        channel=1, channel_width_mhz=160, channel_band="6 GHz",
        phy_mode=None, security="WPA3 Personal", timestamp=t0,
    )
    txt = _channel_hint("2.4 GHz", 1, [ap_6g]).plain
    assert "(no AP heard)" in txt or "(未发现 AP)" in txt


# ---------- P2 #9 / #11 / #12 / #13: mDNS probes, rescan, MiBeacon 0x1019, BonjourDetail ----------

def test_mdns_active_probes_prioritize_oldest_last_seen() -> None:
    poller = mdns.BonjourPoller()
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    # First 35 services are fresh; services 35..39 are much older.
    for i in range(40):
        seen = t0 - timedelta(seconds=500) if i >= 35 else t0
        poller._state[("_http._tcp.local.", f"svc-{i}._http._tcp.local.")] = (
            mdns.BonjourDevice(
                name=f"svc-{i}._http._tcp.local.",
                service_type="_http._tcp.local.",
                host=f"host-{i}.local.",
                addresses=("192.168.1.10",),
                port=80,
                txt={},
                vendor=None,
                category=None,
                first_seen=seen,
                last_seen=seen,
            )
        )

    scheduled: list[str] = []

    class _FakeTask:
        def add_done_callback(self, _cb):
            pass

    class _FakeLoop:
        def create_task(self, coro, *, name=""):
            coro.close()
            scheduled.append(name)
            return _FakeTask()

    poller._zc = object()
    poller._loop = _FakeLoop()
    poller._last_active_probe_monotonic = -9999.0
    poller._maybe_kick_active_probes()

    assert len(scheduled) == 32
    # All 5 oldest entries (#35..#39) must be in the first batch!
    for i in range(35, 40):
        assert any(f"svc-{i}." in s for s in scheduled)


def test_action_rescan_on_mdns_calls_send_meta_query_not_wifi() -> None:
    wifi_rescans: list[bool] = []
    mdns_queries: list[bool] = []
    notices: list[str] = []

    app = tui_app.DitingApp(
        backend=SimpleNamespace(),
        inv={},
        enable_mdns=False,
        enable_lan=False,
    )
    app._view_mode = "mdns"
    app._poller = SimpleNamespace(force_rescan=lambda: wifi_rescans.append(True))
    app._mdns_poller = SimpleNamespace(
        send_meta_query=lambda: mdns_queries.append(True),
    )
    app.notify = lambda msg, **kw: notices.append(str(msg))  # type: ignore[method-assign]

    app.action_rescan()
    assert mdns_queries == [True]
    assert wifi_rescans == []
    assert len(notices) == 1


def test_mibeacon_0x1019_timeout_left_open_decodes_as_open() -> None:
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)

    def _dev(hex_payload: str) -> ble.BLEDevice:
        return ble.BLEDevice(
            identifier="mi-door-1",
            name=None,
            rssi_dbm=-60,
            rssi_smooth=-60,
            vendor="Xiaomi",
            vendor_id=None,
            services=("FE95",),
            service_data=(("FE95", hex_payload),),
            is_connectable=False,
            first_seen=t0,
            last_seen=t0,
            ad_count=1,
        )

    dec = mibeacon.decode(_dev("40508b090119100102"))
    assert dec is not None
    assert dec.get("mibeacon.door_open") is True
    assert dec.get("mibeacon.door_timeout") is True

    dec_closed = mibeacon.decode(_dev("40508b090119100101"))
    assert dec_closed is not None
    assert dec_closed.get("mibeacon.door_open") is False
    assert "mibeacon.door_timeout" not in dec_closed


def test_bonjour_detail_sync_refreshes_cross_surface_snapshots() -> None:
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    dev1 = mdns.BonjourDevice(
        name="a._http._tcp.local.", service_type="_http._tcp.local.",
        host="a.local.", addresses=("192.168.1.5",), port=80,
        txt={}, vendor=None, category=None, first_seen=t0, last_seen=t0,
    )
    dev2 = mdns.BonjourDevice(
        name="b._http._tcp.local.", service_type="_http._tcp.local.",
        host="a.local.", addresses=("192.168.1.5",), port=443,
        txt={}, vendor=None, category=None, first_seen=t0, last_seen=t0,
    )
    fake_app = SimpleNamespace(
        _bonjour_selected_key=("_http._tcp.local.", "a._http._tcp.local."),
        _bonjour_lookup=lambda _k: dev1,
        _bonjour_lan_host_for=lambda _d: None,
        _latest_mdns=[dev1, dev2],
        _latest_ble=["ble-sentinel"],
        _latest_connection="conn-sentinel",
    )

    class _BoundScreen(BonjourDetailScreen):
        @property
        def app(self):  # type: ignore[override]
            return fake_app

    bound = _BoundScreen(device=dev1, latest_mdns=[dev1], latest_ble=[])
    bound.query_one = lambda *a, **k: SimpleNamespace(update=lambda _v: None, scroll_to=lambda **kw: None)  # type: ignore[method-assign]
    bound.sync_to_app_selection()
    assert len(bound._latest_mdns) == 2
    assert bound._latest_ble == ["ble-sentinel"]
    assert bound._latest_connection == "conn-sentinel"
