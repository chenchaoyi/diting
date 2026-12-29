"""Regression tests for Wave 3 TUI ergonomics, narrow-terminal layout, and modal fixes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from diting.events import InsightEvent, LinkStateEvent, NetworkChangeEvent
from diting.i18n import cell_len, set_lang
from diting.mdns import BonjourDevice
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.tui import (
    BonjourDetailScreen,
    DitingApp,
    EventsScreen,
    GroupedFooter,
    ScanPanel,
    WifiDetailScreen,
    _basics_content,
    _ble_header_line,
    _ble_row_line,
    _bonjour_by_host_rows,
    _bonjour_group_hosts,
    _bonjour_header_line,
    _bonjour_row_line,
    _event_format_line,
    _events_filter_match,
    _header_line,
    _help_content,
    _lan_header_line,
    _scan_line,
    _scan_row_keys,
)


class _StubBackend:
    def __init__(self, *, conn: Connection | None, scans: list[ScanResult]) -> None:
        self._conn = conn
        self._scans = scans

    def current_connection(self) -> Connection | None:
        return self._conn

    def scan(self) -> list[ScanResult]:
        return list(self._scans)

    def permission_state(self) -> str:
        return "granted"


def _sample_conn(now: datetime) -> Connection:
    return Connection(
        ssid="Office",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-54,
        noise_dbm=-95,
        tx_rate_mbps=432.0,
        max_link_speed_mbps=600.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Personal",
        mcs_index=9,
        nss=2,
        ip_address="192.168.1.10",
        router_ip="192.168.1.1",
        interface_mac="11:22:33:44:55:66",
        timestamp=now,
    )


def test_narrow_80x24_keeps_list_panel_visible_and_footer_fits():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    scans = [
        ScanResult("Office", "aa:bb:cc:dd:ee:01", -54, -95, 36, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
        ScanResult("Guest", "aa:bb:cc:dd:ee:02", -67, -95, 149, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
    ]
    app = DitingApp(
        _StubBackend(conn=_sample_conn(now), scans=scans),
        NetworkInventory(),
        enable_environment=False,
        enable_latency=False,
        enable_mdns=False,
        enable_lan=False,
    )

    async def go() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.4)
            scan_panel = app.query_one("#scan", ScanPanel)
            assert scan_panel.outer_size.height >= 5
            assert scan_panel.size.height >= 3
            assert app.screen.has_class("-short-screen")

            footer = app.query_one("#footer", GroupedFooter)
            rendered = footer.render().plain
            assert "?" in rendered
            assert "Help" in rendered
            assert cell_len(rendered) <= 78
            await pilot.press("q")

    asyncio.run(go())


def test_table_rows_do_not_wrap_on_narrow_terminals():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    inv = NetworkInventory()
    r = ScanResult("OfficeLongSSIDName", "aa:bb:cc:dd:ee:01", -54, -95, 36, 80, "5 GHz", "802.11ax", "WPA2 Personal", now)
    for line in (
        _header_line(),
        _scan_line(r, None, inv),
        _ble_header_line(),
        _bonjour_header_line(),
        _lan_header_line(),
    ):
        assert line.no_wrap is True
        assert line.overflow == "crop"

    from diting.ble import BLEDevice
    dev = BLEDevice(
        identifier="11111111-2222-3333-4444-555555555555",
        name="Long BLE Device Name",
        rssi_dbm=-62,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=1,
    )
    ble_row = _ble_row_line(dev, now)
    assert ble_row.no_wrap is True
    assert ble_row.overflow == "crop"

    bj = BonjourDevice(
        service_type="_airplay._tcp.local.",
        name="Living Room Speaker Very Long Name._airplay._tcp.local.",
        host="LivingRoom.local.",
        port=7000,
        addresses=("192.168.1.20",),
        txt={},
        vendor="Apple",
        category="AirPlay",
        first_seen=now,
        last_seen=now,
    )
    bj_row = _bonjour_row_line(bj, now)
    assert bj_row.no_wrap is True
    assert bj_row.overflow == "crop"


def test_redacted_wifi_rows_get_unique_keys_and_step_cleanly():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Three TCC-redacted rows on the exact same channel 36.
    redacted = [
        ScanResult(None, None, -48, -95, 36, 80, "5 GHz", None, None, now),
        ScanResult(None, None, -60, -95, 36, 80, "5 GHz", None, None, now),
        ScanResult(None, None, -72, -95, 36, 80, "5 GHz", None, None, now),
    ]
    keys = _scan_row_keys(redacted)
    assert keys == ["#36", "#36#2", "#36#3"]

    app = DitingApp(
        _StubBackend(conn=None, scans=redacted),
        NetworkInventory(),
        enable_environment=False,
        enable_latency=False,
        enable_mdns=False,
        enable_lan=False,
    )

    async def go() -> None:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("down")
            assert app._wifi_selected_key == "#36"
            await pilot.press("down")
            assert app._wifi_selected_key == "#36#2"
            await pilot.press("down")
            assert app._wifi_selected_key == "#36#3"
            assert app._wifi_lookup("#36#3").rssi_dbm == -72
            await pilot.press("q")

    asyncio.run(go())


def test_events_screen_insights_filter_network_change_and_persistence():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    net_ev = NetworkChangeEvent(
        timestamp=now,
        previous_router_ip="192.168.1.1",
        new_router_ip="10.0.0.1",
        new_ssid="Cafe",
    )
    ins_ev = InsightEvent(
        timestamp=now,
        code="packet_loss",
        severity="warn",
        detail={"target": "gateway", "loss_pct": 15.0},
    )
    link_ev = LinkStateEvent(timestamp=now, state="associated", ssid="Cafe", bssid="aa:bb:cc:dd:ee:01")

    inv = NetworkInventory()
    net_line = _event_format_line(net_ev, inv)
    assert net_line is not None
    assert "[NET]" in net_line.plain
    assert "192.168.1.1 → 10.0.0.1" in net_line.plain

    assert _events_filter_match(ins_ev, "insights") is True
    assert _events_filter_match(link_ev, "insights") is False
    assert _events_filter_match(net_ev, "link") is True
    assert _events_filter_match(net_ev, "all") is True

    app = DitingApp(
        _StubBackend(conn=_sample_conn(now), scans=[]),
        inv,
        enable_environment=False,
        enable_latency=False,
        enable_mdns=False,
        enable_lan=False,
    )
    app._events_ring.push(net_ev)
    app._events_ring.push(ins_ev)
    app._events_ring.push(link_ev)

    async def go() -> None:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.2)
            await pilot.press("m")
            await pilot.pause(0.1)
            assert isinstance(app.screen, EventsScreen)
            footer = app.screen._render_footer().plain
            assert "8:insight" in footer
            assert "1:roam" in footer

            await pilot.press("8")
            await pilot.pause(0.1)
            assert app.screen._filter == "insights"
            assert app._events_filter == "insights"

            # Close and reopen: filter must persist!
            await pilot.press("escape")
            await pilot.pause(0.1)
            await pilot.press("m")
            await pilot.pause(0.1)
            assert isinstance(app.screen, EventsScreen)
            assert app.screen._filter == "insights"
            await pilot.press("escape")
            await pilot.press("q")

    asyncio.run(go())


def test_detail_modal_scroll_reset_and_wifi_latest_scan_refresh():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    scans = [
        ScanResult("Office", "aa:bb:cc:dd:ee:01", -52, -95, 36, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
        ScanResult("Guest", "aa:bb:cc:dd:ee:02", -66, -95, 149, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
    ]
    app = DitingApp(
        _StubBackend(conn=_sample_conn(now), scans=scans),
        NetworkInventory(),
        enable_environment=False,
        enable_latency=False,
        enable_mdns=False,
        enable_lan=False,
    )

    async def go() -> None:
        async with app.run_test(size=(100, 26)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("i")
            await pilot.pause(0.1)
            assert isinstance(app.screen, WifiDetailScreen)
            scroll = app.screen.query_one("#wifi-detail-scroll")
            scroll.scroll_to(y=5, animate=False)
            await pilot.pause(0.05)

            # Update cached scan with a third AP, then step down:
            third = ScanResult("NewAP", "aa:bb:cc:dd:ee:03", -70, -95, 44, 80, "5 GHz", "802.11ax", "WPA2 Personal", now)
            app._cached_scan = [*scans, third]
            await pilot.press("down")
            await pilot.pause(0.1)
            assert app.screen._scan.bssid == "aa:bb:cc:dd:ee:02"
            assert any(r.bssid == "aa:bb:cc:dd:ee:03" for r in app.screen._latest_scan)
            assert scroll.scroll_y == 0
            await pilot.press("escape")
            await pilot.press("q")

    asyncio.run(go())


def test_bonjour_case_insensitive_grouping_and_zh_detail_labels():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    d1 = BonjourDevice(
        service_type="_airplay._tcp.local.",
        name="Very Long Studio MacBook Pro Name That Overflows._airplay._tcp.local.",
        host="StudioMac.local.",
        port=7000,
        addresses=("192.168.1.30",),
        txt={"model": "Mac16,1", "osxvers": "15", "srcvers": "770.8", "deviceid": "aa:bb:cc:dd:ee:ff"},
        vendor="Apple",
        vendor_trace="txt-model",
        category="AirPlay",
        first_seen=now,
        last_seen=now,
    )
    d2 = BonjourDevice(
        service_type="_companion-link._tcp.local.",
        name="StudioMac._companion-link._tcp.local.",
        host="studiomac.local.",
        port=49152,
        addresses=("192.168.1.30",),
        txt={},
        vendor="Apple",
        category="Apple Companion",
        first_seen=now,
        last_seen=now,
    )
    groups = _bonjour_group_hosts([d1, d2])
    assert len(groups) == 1
    assert len(groups[0][1]) == 2

    rows = _bonjour_by_host_rows([d1, d2], now)
    assert len(rows) == 1
    assert "…" in rows[0][0].plain

    set_lang("zh")
    try:
        modal = BonjourDetailScreen(device=d1)
        rendered = modal._render_body().plain
        assert "来源 txt-model" in rendered
        assert "型号" in rendered
        assert "固件" in rendered
        assert "设备 MAC" in rendered
    finally:
        set_lang("en")


def test_help_and_basics_accuracy_and_80col_dividers():
    help_body, help_footer = _help_content()
    assert "DITING_LATENCY_WAN_TARGET" in help_body.plain
    assert "DITING_GATEWAY" not in help_body.plain
    assert "DITING_WAN=" not in help_body.plain
    assert "BLE (RSSI/seen/vendor/name)" in help_body.plain
    assert "1–8 / 0" in help_body.plain
    assert help_footer.no_wrap is True
    assert max(cell_len(line) for line in help_footer.plain.splitlines()) <= 72

    _basics_body, basics_footer = _basics_content()
    assert basics_footer.no_wrap is True
    assert max(cell_len(line) for line in basics_footer.plain.splitlines()) <= 72
