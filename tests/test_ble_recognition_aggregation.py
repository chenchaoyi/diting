"""Regression tests for Wave 1: BLE recognition, multi-packet integrity,
anti-overmerge aggregation, presence gate, decoders, familiarity/threats,
and BLE TUI/modal improvements."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from diting import ble, decoders
from diting.ble import (
    BLEDevice,
    BLEHistory,
    BLEPoller,
    detect_advertisement,
    is_silent_device,
    merge_for_display,
    service_category,
    update_from_line,
)
from diting.event_log import EventLogger
from diting.events import BLEDeviceLeftEvent, BLEDeviceSeenEvent
from diting.familiarity import FamiliarityStore, familiarity_key
from diting.network import NetworkInventory
from diting.threats import ThreatEngine
from diting.tui import (
    DitingApp,
    GroupedFooter,
    _ble_categories_line,
    _ble_closest_line,
    _ble_connected_row_line,
    _format_ble_device_seen_event,
)
from diting.tui.detail_modals import BLEDetailScreen as _BLEDetailModal


def _dev(
    identifier: str,
    *,
    name: str | None = None,
    vendor: str | None = None,
    vendor_id: int | None = None,
    services: tuple[str, ...] = (),
    service_data: tuple[tuple[str, str], ...] = (),
    rssi_dbm: int | None = -60,
    rssi_smooth: int | None = None,
    is_connectable: bool = False,
    is_connected: bool = False,
    first_seen: datetime | None = None,
    last_seen: datetime | None = None,
    ad_count: int = 1,
    type_: str | None = None,
    device_class: str | None = None,
    manufacturer_hex: str | None = None,
    tx_power_dbm: int | None = None,
) -> BLEDevice:
    t0 = first_seen or datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    t1 = last_seen or t0
    return BLEDevice(
        identifier=identifier,
        name=name,
        vendor=vendor,
        vendor_id=vendor_id,
        services=services,
        rssi_dbm=rssi_dbm,
        rssi_smooth=rssi_smooth,
        is_connectable=is_connectable,
        is_connected=is_connected,
        first_seen=t0,
        last_seen=t1,
        ad_count=ad_count,
        type=type_,
        device_class=device_class,
        manufacturer_hex=manufacturer_hex,
        service_data=service_data,
        tx_power_dbm=tx_power_dbm,
    )


# ------------------------------------------------------------------
# 1. Multi-packet merging & classification integrity
# ------------------------------------------------------------------


def test_build_device_unions_deduplicates_services_and_merges_service_data():
    import json

    vendors = ble.load_vendors()
    devices: dict[str, BLEDevice] = {}
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Packet 1: duplicate FFF0 + FE95 service_data + Complete Local Name + AirPods Pro 2
    p1 = {
        "id": "aa-1",
        "rssi_dbm": -55,
        "name": "Alex's AirPods Pro",
        "manufacturer_id": 76,
        "manufacturer_hex": "4c0007190114202b668f110008484041ff9b1418000000161f522bc13d",
        "service_uuids": ["FFF0", "FFF1", "FFF0"],
        "service_data": {"FE95": "50585b052a665544332211"},
    }
    update_from_line(devices, json.dumps(p1), vendors=vendors, now=t0)
    # Packet 2: extra service 180F, shortened name prefix, different service_data key,
    # weaker Find My target payload must NOT downgrade AirPods Pro 2.
    p2 = {
        "id": "aa-1",
        "rssi_dbm": -58,
        "name": "Alex's AirPods",
        "manufacturer_id": 76,
        "manufacturer_hex": "4c0012020003",
        "service_uuids": ["180F"],
        "service_data": {"FCC0": "010203"},
    }
    update_from_line(devices, json.dumps(p2), vendors=vendors, now=t0 + timedelta(seconds=2))
    d = devices["aa-1"]
    assert d.services == ("FFF0", "FFF1", "180F")
    assert dict(d.service_data) == {"FE95": "50585b052a665544332211", "FCC0": "010203"}
    assert d.name == "Alex's AirPods Pro"
    assert d.type == "AirPods Pro 2"
    assert d.device_class == "Audio"


def test_split_adv_and_scan_rsp_identifies_samsung_smarttag():
    import json

    vendors = ble.load_vendors()
    devices: dict[str, BLEDevice] = {}
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    p1 = {"id": "st-1", "rssi_dbm": -62, "manufacturer_id": 0x0075, "manufacturer_hex": "750042040101"}
    p2 = {"id": "st-1", "rssi_dbm": -60, "service_uuids": ["FD5A"]}
    update_from_line(devices, json.dumps(p1), vendors=vendors, now=t0)
    update_from_line(devices, json.dumps(p2), vendors=vendors, now=t0 + timedelta(seconds=1))
    d = devices["st-1"]
    assert d.type == "SmartTag"
    assert d.device_class == "Tracker"


def test_build_device_enriches_ms_cdp_windows_desktop_and_govee_override():
    import json

    vendors = ble.load_vendors()
    devices: dict[str, BLEDevice] = {}
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    win = {
        "id": "win-1",
        "rssi_dbm": -65,
        "manufacturer_id": 6,
        "manufacturer_hex": "060001092022f4b3089e668d714d464c8a66c5677f7fb32a07b6682ea5",
    }
    update_from_line(devices, json.dumps(win), vendors=vendors, now=t0)
    assert devices["win-1"].type == "Windows Desktop"
    assert devices["win-1"].device_class == "Computer"

    govee = {
        "id": "gv-1",
        "rssi_dbm": -70,
        "name": "Govee_H5179_1234",
        "manufacturer_id": 0x0001,
        "manufacturer_hex": "010001020304",
    }
    update_from_line(devices, json.dumps(govee), vendors=vendors, now=t0)
    assert devices["gv-1"].vendor == "Govee"


def test_is_silent_device_respects_service_data_and_service_category_long_uuids():
    d = _dev("s1", service_data=(("FDEE", "010203"),))
    assert not is_silent_device(d)
    assert service_category("ADABFB00-6E7D-4601-BDA2-BFFAA68956BA") == "Google (Fitbit)"


# ------------------------------------------------------------------
# 2. Anti-overmerge aggregation & authoritative identity fusion
# ------------------------------------------------------------------


def test_merge_for_display_does_not_collapse_concurrent_windows_pcs_or_iphones():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=6)
    pc1 = _dev(
        "pc-1",
        vendor="Microsoft",
        vendor_id=6,
        type_="Windows Desktop",
        device_class="Computer",
        rssi_dbm=-65,
        rssi_smooth=-65,
        first_seen=t0,
        last_seen=t1,
        ad_count=5,
        manufacturer_hex="060001092022aaaaaaaa111111111111111111111111",
    )
    pc2 = _dev(
        "pc-2",
        vendor="Microsoft",
        vendor_id=6,
        type_="Windows Desktop",
        device_class="Computer",
        rssi_dbm=-67,
        rssi_smooth=-67,
        first_seen=t0 + timedelta(seconds=1),
        last_seen=t1,
        ad_count=5,
        manufacturer_hex="060001092022bbbbbbbb222222222222222222222222",
    )
    merged = merge_for_display([pc1, pc2])
    assert len(merged) == 2
    assert all(m.merged_count == 1 for m in merged)


def test_merge_for_display_collapses_personalized_same_name_across_20db_and_mibeacon_mac():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Left/right AirPods Pro + case at -35 dBm and -47 dBm (12 dB > default 10 dB)
    bud_l = _dev(
        "pod-l",
        name="Alex's AirPods Pro",
        vendor="Apple, Inc.",
        vendor_id=76,
        type_="AirPods Pro 2",
        device_class="Audio",
        rssi_dbm=-35,
        rssi_smooth=-35,
        first_seen=t0,
        last_seen=t0 + timedelta(seconds=5),
    )
    bud_r = _dev(
        "pod-r",
        name="Alex's AirPods Pro",
        vendor="Apple, Inc.",
        vendor_id=76,
        type_="Find My target",
        rssi_dbm=-47,
        rssi_smooth=-47,
        first_seen=t0 + timedelta(seconds=2),
        last_seen=t0 + timedelta(seconds=6),
    )
    # MiBeacon FE95 with identical embedded MAC across two rotating UUIDs & 20 dB apart
    mi1 = _dev(
        "mi-1",
        rssi_dbm=-55,
        rssi_smooth=-55,
        first_seen=t0,
        service_data=(("FE95", "50585b052a665544332211"),),
    )
    mi2 = _dev(
        "mi-2",
        rssi_dbm=-75,
        rssi_smooth=-75,
        first_seen=t0 + timedelta(seconds=3),
        service_data=(("FE95", "50585b052b665544332211"),),
    )
    merged = merge_for_display([bud_l, bud_r, mi1, mi2])
    assert len(merged) == 2
    pods = next(m for m in merged if m.name == "Alex's AirPods Pro")
    assert pods.merged_count == 2
    assert pods.identifier == "pod-l"  # sticky earliest first_seen
    assert pods.type == "AirPods Pro 2"
    mi = next(m for m in merged if m.identifier == "mi-1")
    assert mi.merged_count == 2


def test_merge_for_display_enforces_service_jaccard_and_sticky_identifier():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Disjoint services under same vendor_id must NOT merge
    d_hid = _dev("n1", vendor_id=0x0059, services=("1812",), rssi_dbm=-60, first_seen=t0)
    d_hr = _dev("n2", vendor_id=0x0059, services=("180D",), rssi_dbm=-61, first_seen=t0 + timedelta(seconds=5))
    merged = merge_for_display([d_hid, d_hr])
    assert len(merged) == 2

    # Sequential rotation where newer member is 1 dB stronger keeps earliest id sticky
    old = _dev("rot-old", vendor_id=76, device_class="iPhone", rssi_dbm=-62, first_seen=t0, last_seen=t0)
    new = _dev("rot-new", vendor_id=76, device_class="iPhone", rssi_dbm=-61, first_seen=t0 + timedelta(seconds=5), last_seen=t0 + timedelta(seconds=5))
    folded = merge_for_display([old, new])
    assert len(folded) == 1
    assert folded[0].identifier == "rot-old"
    assert folded[0].rssi_dbm == -61


# ------------------------------------------------------------------
# 3. Presence gate single-packet ghost fix & connected disconnect/reconnect
# ------------------------------------------------------------------


def test_presence_gate_blocks_single_packet_ghost_over_30s_ttl():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    poller = BLEPoller("/fake", ttl_s=30.0, presence_gate_s=5.0)
    # Single advert at t0: first_seen == last_seen == t0
    poller._devices["ghost-1"] = _dev("ghost-1", vendor="Microsoft", vendor_id=6, first_seen=t0, last_seen=t0, ad_count=1)
    poller._detect_transitions(t0 + timedelta(seconds=1))
    poller._detect_transitions(t0 + timedelta(seconds=10))
    poller._detect_transitions(t0 + timedelta(seconds=35))
    events = poller.drain_transitions()
    assert events == []


def test_connected_peripheral_emits_left_on_disconnect_and_seen_on_reconnect():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    poller = BLEPoller("/fake", ttl_s=30.0, presence_gate_s=5.0)
    dev = _dev("aa-bb-cc-11-22-33", name="AirPods Pro", vendor="Apple, Inc.", is_connected=True, rssi_dbm=None, first_seen=t0, last_seen=t0)
    poller._connected[dev.identifier] = dev
    poller._detect_transitions(t0)
    ev1 = poller.drain_transitions()
    assert len(ev1) == 1 and isinstance(ev1[0], BLEDeviceSeenEvent)

    # Disconnect
    poller._connected.clear()
    poller._detect_transitions(t0 + timedelta(seconds=15))
    ev2 = poller.drain_transitions()
    assert len(ev2) == 1 and isinstance(ev2[0], BLEDeviceLeftEvent)
    assert ev2[0].seen_for_seconds == pytest.approx(15.0)

    # Reconnect
    poller._connected[dev.identifier] = dev
    poller._detect_transitions(t0 + timedelta(seconds=30))
    ev3 = poller.drain_transitions()
    assert len(ev3) == 1 and isinstance(ev3[0], BLEDeviceSeenEvent)


# ------------------------------------------------------------------
# 4. Expanded decoders (BTHome, MiBeacon, Google FMDN, Huawei, iBeacon, HomeKit)
# ------------------------------------------------------------------


def test_expanded_decoders_bthome_mibeacon_fmdn_huawei_ibeacon_homekit():
    # BTHome v2: door(0x1a=1) + occupancy(0x23=1) + temperature(0x02=25.00°C)
    bth = _dev("b1", service_data=(("FCD2", "401a01230102c409"),))
    out_bth = decoders.decode_all(bth)
    assert out_bth["bthome.door"] == 1
    assert out_bth["bthome.occupancy"] == 1
    assert out_bth["bthome.temperature_c"] == 25.0

    # MiBeacon plaintext object: temp 23.4°C (0x00EA) + battery 88%
    mi = _dev("m1", service_data=(("FE95", "50585b052a665544332211041002ea000a100158"),))
    out_mi = decoders.decode_all(mi)
    assert out_mi["mibeacon.temperature_c"] == 23.4
    assert out_mi["mibeacon.battery_pct"] == 88

    # Google FMDN on FEAA (0x40 + 20-byte EID + flags)
    fmdn_hex = "40" + "ab" * 20 + "01"
    fmdn = _dev("f1", service_data=(("FEAA", fmdn_hex),))
    out_fmdn = decoders.decode_all(fmdn)
    assert out_fmdn["eddystone.frame"] == "FMDN"
    assert detect_advertisement({"service_data": {"FEAA": fmdn_hex}}) == ("Google Find My tracker", None)

    # Huawei CID 0x027D (no generic mfg.* double emission)
    hw = _dev("h1", vendor_id=0x027D, manufacturer_hex="7d022019aabbcc")
    out_hw = decoders.decode_all(hw)
    assert out_hw["huawei.cid"] == "0x027d"
    assert "mfg.cid" not in out_hw

    # Compound Apple frame: 2-byte Find My + iBeacon
    comp_hex = "4c00120200030215550e8400e29b41d4a7164466554400000001002ac5"
    comp = _dev("c1", vendor_id=76, manufacturer_hex=comp_hex)
    out_comp = decoders.decode_all(comp)
    assert out_comp["ibeacon.major"] == 1
    assert out_comp["ibeacon.minor"] == 42

    # Apple HomeKit (0x06) Door Lock (category 6)
    hk = _dev("hk1", vendor_id=76, manufacturer_hex="4c00060c011122334455660600010002")
    out_hk = decoders.decode_all(hk)
    assert out_hk["homekit.category"] == "Door Lock"
    assert out_hk["homekit.device_id"] == "11:22:33:44:55:66"


# ------------------------------------------------------------------
# 5. Familiarity static sub-identity, no stable_id on ble:vg:, AirTag follows_you
# ------------------------------------------------------------------


def test_familiarity_event_log_and_threats_tracker_tracking(tmp_path):
    # Static Ruuvi MAC key stays constant even when temperature bytes change
    k1 = familiarity_key("ble", vendor_id=0x0499, manufacturer_hex="99040512fc5394c37c0004fffc040cac364200cdcbb8334c884f")
    k2 = familiarity_key("ble", vendor_id=0x0499, manufacturer_hex="99040519995394c37c0004fffc040cac364200cecbb8334c884f")
    assert k1 == k2 == "ble:ruuvi:cb:b8:33:4c:88:4f"

    # Coarse ble:vg: must NOT emit stable_id
    store = FamiliarityStore(tmp_path / "fam.json")
    captured: list[dict] = []
    logger = EventLogger(sink=None)
    logger.set_familiarity_store(store)
    logger.add_observer(captured.append)
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    logger.emit_ble_device_seen(BLEDeviceSeenEvent(
        timestamp=t0,
        identifier="rand-1",
        name=None,
        vendor="Samsung Electronics Co., Ltd.",
        rssi_dbm=-70,
        service_categories=(),
        vendor_id=0x0075,
        manufacturer_hex=None,
    ))
    assert captured[0]["familiarity"] == "first_time"
    assert "stable_id" not in captured[0]

    # ThreatEngine tracks separated AirTag across 2 network epochs even when familiarity is None
    engine = ThreatEngine()
    engine.observe({
        "ts": t0.isoformat(),
        "type": "ble_device_seen",
        "identifier": "airtag-key-1",
        "device_type": "AirTag",
        "vendor": "Apple, Inc.",
    })
    engine.observe({
        "ts": (t0 + timedelta(minutes=10)).isoformat(),
        "type": "network_change",
        "previous_router_ip": "192.168.1.1",
        "new_router_ip": "10.0.0.1",
    })
    engine.observe({
        "ts": (t0 + timedelta(minutes=11)).isoformat(),
        "type": "ble_device_seen",
        "identifier": "airtag-key-1",
        "device_type": "AirTag",
        "vendor": "Apple, Inc.",
    })
    threats = engine.collect(t0 + timedelta(minutes=11))
    assert any(th.code == "follows_you" for th in threats)


# ------------------------------------------------------------------
# 6. BLE detail distance calibration, BLEHistory dedup, diagnostics & sort
# ------------------------------------------------------------------


def test_ble_history_dedup_detail_distance_and_diagnostics():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    hist = BLEHistory()
    hist.record("d1", t0, -60)
    hist.record("d1", t0, -60)
    assert len(hist.get("d1")) == 1

    # AD 0x0A Tx Power +8 dBm at RSSI -52 dBm -> ref_1m = -33 dBm -> ~8.9 m (not 1000 m!)
    d = _dev("d1", vendor="Apple, Inc.", vendor_id=76, rssi_dbm=-52, tx_power_dbm=8)
    modal = _BLEDetailModal(device=d, history=[(t0, -52)])
    body = modal._render_body().plain
    assert "~8.9 m" in body

    # Service-data-only device omits useless "(no manufacturer-specific data)"
    sd_dev = _dev("sd1", type_="BTHome sensor", service_data=(("FCD2", "40015a"),))
    sd_body = _BLEDetailModal(device=sd_dev)._render_body().plain
    assert "(no manufacturer-specific data)" not in sd_body

    # Categories line counts Amazfit / Zepp + Wearable ONCE (not both)
    amaz = _dev("z1", type_="Amazfit / Zepp", device_class="Wearable", services=("180A",))
    cats = _ble_categories_line([amaz]).plain
    assert "1 Wearable" in cats
    assert "Amazfit" not in cats

    # Closest line ranks by rssi_smooth (matching Row #1)
    a = _dev("a", name="SmoothCloser", rssi_dbm=-70, rssi_smooth=-55)
    b = _dev("b", name="RawSpike", rssi_dbm=-50, rssi_smooth=-68)
    assert "SmoothCloser" in _ble_closest_line([a, b]).plain

    # Connected row shows trailing MAC bytes instead of OUI prefix
    conn = _dev("a4-c6-f0-d6-1d-62", name="AirPods Pro", vendor="Apple, Inc.", is_connected=True, rssi_dbm=None)
    assert "d6-1d-62" in _ble_connected_row_line(conn).plain

    # Redundant vendor prefix collapsed in BLE seen event
    ev = BLEDeviceSeenEvent(
        timestamp=t0,
        identifier="hw1",
        name=None,
        vendor="Huawei Technologies Co., Ltd.",
        rssi_dbm=-70,
        service_categories=(),
        device_type="Huawei Nearby",
    )
    rendered = _format_ble_device_seen_event(ev).plain
    assert "Huawei Nearby" in rendered
    assert "HUAWEI  ·  Huawei Nearby" not in rendered


def test_ble_view_supports_sort_cycling_and_footer_advertises_sort():
    class _FakeBackend:
        name = "Fake"
        def get_connection(self):
            return None
        def scan(self):
            return []
        def permission_state(self):
            return "granted"

    async def _run() -> None:
        app = DitingApp(
            backend=_FakeBackend(),
            inv=NetworkInventory(),
            enable_latency=False,
            enable_environment=False,
            enable_mdns=False,
            enable_lan=False,
        )
        async with app.run_test(size=(120, 40)) as pilot:
            app._latest_ble = [
                _dev("id-b", name="Bravo", vendor="Zeta", rssi_dbm=-60, rssi_smooth=-60),
                _dev("id-a", name="Alpha", vendor="Acme", rssi_dbm=-70, rssi_smooth=-70),
            ]
            app._ble_permission_state = "granted"
            await pilot.press("n")  # Wi-Fi -> BLE
            await pilot.pause()
            footer = app.query_one("#footer", GroupedFooter)
            assert "Sort" in str(footer.render())
            assert app._ble_ordered_ids() == ["id-b", "id-a"]
            await pilot.press("s")  # rssi -> seen
            await pilot.pause()
            assert app._ble_sort_mode == "seen"
            await pilot.press("s")  # seen -> vendor
            await pilot.pause()
            assert app._ble_sort_mode == "vendor"
            assert app._ble_ordered_ids() == ["id-a", "id-b"]
            await pilot.press("s")  # vendor -> name
            await pilot.pause()
            assert app._ble_sort_mode == "name"
            assert app._ble_ordered_ids() == ["id-a", "id-b"]

    asyncio.run(_run())
