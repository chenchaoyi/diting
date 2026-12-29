"""Regression tests for Wave 5 clean-room convergence P1 fixes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from diting.ble import BLEDevice
from diting.cli.troubleshoot_cmd import _render_human
from diting.decoders import bthome, mibeacon
from diting.i18n import set_lang
from diting.mdns import BonjourDevice, BonjourPoller
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.tui import BLEDetailScreen, DitingApp, WifiDetailScreen


def _ble(ident: str, *, mfg_hex: str | None = None, sd: tuple[tuple[str, str], ...] = ()) -> BLEDevice:
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    return BLEDevice(
        identifier=ident,
        name=None,
        vendor="Microsoft" if mfg_hex else None,
        vendor_id=0x0006 if mfg_hex else None,
        services=(),
        rssi_dbm=-65,
        rssi_smooth=-65,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=2,
        manufacturer_hex=mfg_hex,
        service_data=sd,
    )


def test_bthome_0x56_conductivity_and_0x5e_direction_lengths():
    # 0x56 uint16 LE = 0x03e8 (1000 uS/cm) followed by 0x01 battery 100%
    d_cond = _ble("bt-cond", sd=(("FCD2", "4056e8030164"),))
    out_cond = bthome.decode(d_cond)
    assert out_cond is not None
    assert out_cond["bthome.conductivity_us_cm"] == 1000.0
    assert out_cond["bthome.battery_pct"] == 100.0

    # 0x5E uint16 LE = 0x4650 (18000 * 0.01 = 180.0 deg) followed by 0x01 battery 100%
    d_dir = _ble("bt-dir", sd=(("FCD2", "405e50460164"),))
    out_dir = bthome.decode(d_dir)
    assert out_dir is not None
    assert out_dir["bthome.direction_deg"] == 180.0
    assert out_dir["bthome.battery_pct"] == 100.0
    assert "bthome.uv_index" not in out_dir


def test_mibeacon_0x1017_no_motion_idle_and_0x000f_dark_room_motion():
    # 0x1017: 4-byte uint32 LE idle seconds = 120 (0x00000078)
    d_idle = _ble("mi-idle", sd=(("FE95", "4000aa010117100478000000"),))
    out_idle = mibeacon.decode(d_idle)
    assert out_idle is not None
    assert out_idle["mibeacon.no_motion_s"] == 120
    assert out_idle["mibeacon.motion"] is False

    # 0x1017: 0 seconds idle -> motion True
    d_active = _ble("mi-act", sd=(("FE95", "4000aa010117100400000000"),))
    out_active = mibeacon.decode(d_active)
    assert out_active is not None
    assert out_active["mibeacon.no_motion_s"] == 0
    assert out_active["mibeacon.motion"] is True

    # 0x000F: motion event at 0 lux (dark room) -> motion True, illuminance_lux 0
    d_dark = _ble("mi-dark", sd=(("FE95", "4000aa01010f0003000000"),))
    out_dark = mibeacon.decode(d_dark)
    assert out_dark is not None
    assert out_dark["mibeacon.motion"] is True
    assert out_dark["mibeacon.illuminance_lux"] == 0


def test_troubleshoot_network_changes_label_localized_en_and_zh():
    res = {
        "scenario": "zoom",
        "source": "log",
        "verdict": "warn",
        "checks": [
            {
                "name": "network_changes",
                "status": "warn",
                "summary": "log spans 2 network switches — metrics mix multiple networks",
            }
        ],
        "recommendations": [],
    }
    set_lang("en")
    en_out = _render_human(res)
    assert "Network changes:" in en_out
    assert "network_changes:" not in en_out

    set_lang("zh")
    try:
        zh_out = _render_human(res)
        assert "网络切换:" in zh_out
        assert "network_changes:" not in zh_out
    finally:
        set_lang("en")


def test_ble_detail_decoded_key_value_spacing():
    # Microsoft CDP 0x09 Windows Desktop produces 16-char leaf `device_type_name`.
    dev = _ble("ms-1", mfg_hex="060001092022a6fadb54dee5da5af915a53833062501f5610fff2f84a3")
    rendered = BLEDetailScreen(device=dev)._render_body().plain
    assert "device_type_name" in rendered
    assert "device_type_nameWindows" not in rendered
    assert "device_type_name  " in rendered


def test_bonjour_batch_preserves_causal_order_for_same_key():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    poller = BonjourPoller(snapshot_interval_s=0.02)
    key = ("_airplay._tcp.local.", "LivingRoom._airplay._tcp.local.")
    poller._state[key] = BonjourDevice(
        service_type=key[0],
        name=key[1],
        host="LivingRoom.local.",
        port=7000,
        addresses=("192.168.1.50",),
        txt={},
        vendor="Apple",
        category="AirPlay",
        first_seen=now,
        last_seen=now,
    )

    executed: list[str] = []

    async def fake_apply(op: str, type_: str, name: str) -> None:
        executed.append(op)
        if op == "update":
            await asyncio.sleep(0.01)
            poller._state[(type_, name)] = poller._state.get((type_, name)) or BonjourDevice(
                service_type=type_, name=name, host="LivingRoom.local.", port=7000,
                addresses=("192.168.1.50",), txt={}, vendor="Apple", category="AirPlay",
                first_seen=now, last_seen=now,
            )
        elif op == "remove":
            poller._state.pop((type_, name), None)

    poller._apply_callback = fake_apply  # type: ignore[method-assign]
    poller._start_browser = lambda: None  # type: ignore[method-assign]
    poller._maybe_kick_active_probes = lambda: None  # type: ignore[method-assign]
    poller._refresh_liveness_from_cache = lambda _now: None  # type: ignore[method-assign]
    poller._expire_stale = lambda _now: None  # type: ignore[method-assign]

    async def run() -> None:
        poller._queue.put_nowait(("update", key[0], key[1]))
        poller._queue.put_nowait(("remove", key[0], key[1]))
        async for _snap in poller.events():
            poller.stop()
            break

    asyncio.run(run())
    assert executed == ["update", "remove"]
    assert key not in poller._state


def test_detail_modal_preserves_scroll_on_same_item_refresh_and_resets_on_step():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Office", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=-50, noise_dbm=-95,
        tx_rate_mbps=400.0, channel=36, channel_width_mhz=80,
        channel_band="5 GHz", phy_mode="802.11ax", security="WPA2 Personal",
        mcs_index=9, nss=2, timestamp=now,
    )
    scans = [
        ScanResult("Office", "aa:bb:cc:dd:ee:01", -50, -95, 36, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
        ScanResult("Guest", "aa:bb:cc:dd:ee:02", -66, -95, 149, 80, "5 GHz", "802.11ax", "WPA2 Personal", now),
    ]

    class _Stub:
        def current_connection(self):
            return conn
        def scan(self):
            return list(scans)
        def permission_state(self):
            return "granted"

    app = DitingApp(
        _Stub(),
        NetworkInventory(),
        enable_environment=False,
        enable_latency=False,
        enable_mdns=False,
        enable_lan=False,
    )

    async def go() -> None:
        async with app.run_test(size=(100, 18)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("i")
            await pilot.pause(0.1)
            assert isinstance(app.screen, WifiDetailScreen)
            scroll = app.screen.query_one("#wifi-detail-scroll")
            scroll.scroll_to(y=4, animate=False)
            await pilot.pause(0.05)
            scrolled_y = scroll.scroll_y
            assert scrolled_y > 0

            # Same-item refresh (e.g. background BLE/Wi-Fi tick) MUST NOT reset scroll!
            app._sync_open_detail_modal(BLEDetailScreen)
            app._sync_open_detail_modal()
            await pilot.pause(0.05)
            assert scroll.scroll_y == scrolled_y

            # Stepping to a different row MUST reset scroll to 0!
            await pilot.press("down")
            await pilot.pause(0.1)
            assert app.screen._scan.bssid == "aa:bb:cc:dd:ee:02"
            assert scroll.scroll_y == 0
            await pilot.press("escape")
            await pilot.press("q")

    asyncio.run(go())
