"""Tests for ble-deep-identification decoders, SIG appearance table, and classifiers."""
from __future__ import annotations

from datetime import datetime, timezone

from diting.ble import (
    BLEDevice,
    detect_advertisement,
    is_ephemeral_token_name,
    load_appearances,
    lookup_member_vendor,
    lookup_name_vendor,
)
from diting.decoders import decode_all


def _dev(**kwargs) -> BLEDevice:
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    defaults = dict(
        identifier="00000000-0000-0000-0000-000000000001",
        name=None,
        vendor=None,
        vendor_id=None,
        services=(),
        rssi_dbm=-60,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=1,
    )
    defaults.update(kwargs)
    return BLEDevice(**defaults)


def test_load_appearances_resolves_standard_codes() -> None:
    appearances = load_appearances()
    assert len(appearances) >= 200
    assert appearances[961] == "Keyboard"
    assert appearances[962] == "Mouse"
    assert appearances[64] == "Phone"


def test_apple_proximity_pairing_model_and_battery() -> None:
    mfg_hex = "4c00071901142020874903000000000000000000000000000000000000"
    d = _dev(vendor_id=0x004C, manufacturer_hex=mfg_hex)
    decoded = decode_all(d)
    assert decoded["apple_proximity.model_id"] == "0x1420"
    assert decoded["apple_proximity.model"] == "AirPods Pro 2"
    assert decoded["apple_proximity.battery_left_pct"] == 80
    assert decoded["apple_proximity.battery_right_pct"] == 70
    assert decoded["apple_proximity.battery_case_pct"] == 90
    assert decoded["apple_proximity.charging_case"] is True
    assert decoded["apple_proximity.lid_open_count"] == 3

    dtype, dclass = detect_advertisement(
        {"manufacturer_id": 0x004C, "manufacturer_hex": mfg_hex}
    )
    assert dtype == "AirPods Pro 2"
    assert dclass is None


def test_mibeacon_decodes_product_model_and_mac() -> None:
    # fc=0x5850 (v5, mac_included=0x0010, object_included=0x0040), pid=0x055b, seq=0x2a, mac=11:22:33:44:55:66
    sd = (("FE95", "50585b052a665544332211041002"),)
    d = _dev(service_data=sd)
    decoded = decode_all(d)
    assert decoded["mibeacon.version"] == 5
    assert decoded["mibeacon.product_id"] == "0x055b"
    assert decoded["mibeacon.model"] == "Mijia Thermometer 2 (LYWSD03MMC)"
    assert decoded["mibeacon.frame_seq"] == 0x2A
    assert decoded["mibeacon.encrypted"] is False
    assert decoded["mibeacon.mac"] == "11:22:33:44:55:66"

    dtype, _ = detect_advertisement({"service_data": {"FE95": "50585b052a665544332211041002"}})
    assert dtype == "Mijia Thermometer 2 (LYWSD03MMC)"


def test_fast_pair_discoverable_and_account_filter() -> None:
    d1 = _dev(service_data=(("FE2C", "d5bc6b"),))
    dec1 = decode_all(d1)
    assert dec1["fast_pair.mode"] == "discoverable"
    assert dec1["fast_pair.model_id"] == "0xd5bc6b"
    assert dec1["fast_pair.model"] == "Sony WH-1000XM5"
    assert detect_advertisement({"service_data": {"FE2C": "d5bc6b"}})[0] == "Sony WH-1000XM5"

    d2 = _dev(service_data=(("FE2C", "00501122334455"),))
    dec2 = decode_all(d2)
    assert dec2["fast_pair.mode"] == "account_key_filter"
    assert dec2["fast_pair.body_len"] == 7
    assert detect_advertisement({"service_data": {"FE2C": "00501122334455"}})[0] == "Google Fast Pair"


def test_bthome_v2_decodes_battery_temp_humidity() -> None:
    # 0x40 (v2 unencrypted), 0x01 0x5a (90%), 0x02 0xca 0x09 (25.06 C), 0x03 0xbf 0x13 (50.55%)
    d = _dev(service_data=(("FCD2", "40015a02ca0903bf13"),))
    decoded = decode_all(d)
    assert decoded["bthome.version"] == 2
    assert decoded["bthome.encrypted"] is False
    assert decoded["bthome.battery_pct"] == 90
    assert decoded["bthome.temperature_c"] == 25.06
    assert decoded["bthome.humidity_pct"] == 50.55
    assert detect_advertisement({"service_data": {"FCD2": "40015a02ca0903bf13"}})[0] == "BTHome sensor"


def test_matter_commissioning_decodes_vid_pid_discriminator() -> None:
    # opcode=0, disc=0x0f01 & 0x0fff = 3841, ver=0, vid=0x1001, pid=0x2002
    d = _dev(service_data=(("FFF6", "00010f0110022000"),))
    decoded = decode_all(d)
    assert decoded["matter.opcode"] == 0
    assert decoded["matter.discriminator"] == 3841
    assert decoded["matter.vendor_id"] == "0x1001"
    assert decoded["matter.product_id"] == "0x2002"
    assert detect_advertisement({"service_data": {"FFF6": "00010f0110022000"}})[0] == "Matter device"


def test_standard_gatt_and_128bit_uuids_classify_cleanly() -> None:
    assert detect_advertisement({"service_uuids": ["1812"]}) == ("HID peripheral", None)
    assert detect_advertisement({"service_uuids": ["180D"]}) == ("Heart Rate monitor", None)
    assert detect_advertisement({"service_uuids": ["1852"]}) == ("LE Audio", None)
    assert lookup_member_vendor(["cba20d00-224d-11e6-9fb8-0002a5d5c51b"], {}) == "Woan Technology (SwitchBot)"
    assert lookup_member_vendor(["6e400001-b5a3-f393-e0a9-e50e24dcca9e"], {}) == "Nordic Semiconductor ASA"
    assert lookup_name_vendor("Keychron K3 Pro") == "Keychron"
    assert lookup_name_vendor("LYWSD03MMC") == "Xiaomi (Mijia)"
    assert lookup_name_vendor("S0123456789abcdefC") == "Tesla"


def test_new_decoders_abstain_on_malformed_input() -> None:
    for bad in (
        _dev(vendor_id=0x004C, manufacturer_hex="4c000701"),
        _dev(service_data=(("FE95", "zzzz"), ("FE2C", "01"), ("FCD2", "20"), ("FFF6", "0001"))),
    ):
        # Must never raise on truncated or non-hex bytes.
        result = decode_all(bad)
        assert isinstance(result, dict)


def test_cid_zero_and_protocol_uuids_do_not_misattribute_vendors() -> None:
    from diting.ble import lookup_vendor

    assert lookup_vendor(0, {0: "Ericsson AB", 76: "Apple, Inc."}) is None
    assert lookup_vendor(76, {0: "Ericsson AB", 76: "Apple, Inc."}) == "Apple, Inc."
    # Cross-vendor protocol UUIDs must not claim Google/CSA as hardware vendor.
    member_table = {"FE2C": "Google LLC", "FEAA": "Google LLC", "FD2A": "Sony Corporation"}
    assert lookup_member_vendor(["FE2C"], member_table) is None
    assert lookup_member_vendor(["FEAA"], member_table) is None
    assert lookup_member_vendor(["FE2C", "FD2A"], member_table) == "Sony Corporation"


def test_bose_member_uuid_overrides_colliding_cid() -> None:
    from diting.ble import _build_device

    dev = _build_device(
        {
            "id": "bose-1",
            "manufacturer_id": 0x0901,
            "manufacturer_hex": "01095112aed0789f",
            "service_uuids": ["FEBE", "FDD2", "FE26"],
            "rssi_dbm": -78,
        },
        vendors={0x0901: "Lucimed"},
        prior=None,
    )
    assert dev is not None
    assert dev.vendor == "Bose Corporation"


def test_compound_apple_continuity_prefers_airpods_and_keeps_device_class() -> None:
    # 0x12 Find My followed by 0x07 AirPods Pro 2 Proximity Pairing in one frame.
    compound_airpods = "4c0012026e03071901142020874903" + "00" * 18
    t, dc = detect_advertisement(
        {"manufacturer_id": 0x004C, "manufacturer_hex": compound_airpods, "name": "Chaoyi's AirPods Pro"}
    )
    assert t == "AirPods Pro 2"
    assert dc is None

    # 0x0C Handoff followed by 0x10 Nearby Info (iPhone).
    handoff_nearby = "4c000c0e01082eb8ce5ae1dbc2dfa97917631006731d54f15038"
    t2, dc2 = detect_advertisement(
        {"manufacturer_id": 0x004C, "manufacturer_hex": handoff_nearby}
    )
    assert t2 == "Handoff"
    assert dc2 == "iPhone"


def test_ephemeral_token_name_and_new_brand_patterns() -> None:
    from diting.ble import is_ephemeral_token_name

    assert is_ephemeral_token_name("NGNSCTGi1VWQot0QpKQUXGV20") is True
    assert is_ephemeral_token_name("NZJ2yyP5jvkcrrzEZ/TTa1b2") is True
    assert is_ephemeral_token_name("ccy MBP2024 M4 Office") is False
    assert is_ephemeral_token_name("Chaoyi's AirPods Pro") is False
    assert is_ephemeral_token_name("Venu 4 45mm") is False
    assert is_ephemeral_token_name("BOE_d49e3b416bd9") is False

    assert lookup_name_vendor("ccy MBP2024 M4 Office") == "Apple, Inc."
    assert lookup_name_vendor("AAAAiPhone") == "Apple, Inc."
    assert lookup_name_vendor("Venu 4 45mm") == "Garmin"
    assert lookup_name_vendor("MOMENTUM 4") == "Sennheiser"
    assert lookup_name_vendor("BOE_d49e3b416bd9") == "BOE"


def test_connected_same_name_merges_across_rssi_and_null_vendor_id() -> None:
    from diting.ble import merge_for_display

    now = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    a = BLEDevice(
        identifier="id-1",
        name="Chaoyi’s AirPods Pro",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-39,
        rssi_smooth=-39,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=5,
        is_connected=True,
    )
    b = BLEDevice(
        identifier="id-2",
        name="Chaoyi’s AirPods Pro",
        vendor=None,
        vendor_id=None,
        services=("180F",),
        rssi_dbm=-54,
        rssi_smooth=-54,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=2,
        is_connected=True,
    )
    merged = merge_for_display([a, b])
    assert len(merged) == 1
    assert merged[0].merged_count == 2
    assert merged[0].is_connected is True
    assert merged[0].vendor == "Apple, Inc."
    assert merged[0].vendor_id == 0x004C
    assert "180F" in merged[0].services


def test_ms_cdp_decodes_device_type_name() -> None:
    d = _dev(
        vendor_id=0x0006,
        manufacturer_hex="0600010920220ec5e307cc2030aa4bf17bbf",
    )
    decoded = decode_all(d)
    assert decoded["ms_cdp.device_type"] == "0x09"
    assert decoded["ms_cdp.device_type_name"] == "Windows Desktop"


def test_corebluetooth_app_payload_uuids_do_not_hijack_mac_vendor() -> None:
    # Real-world capture: a Mac ("steven的Mac") running a client app that
    # packs 10 payload bytes into 5 non-SIG 16-bit UUIDs alongside FE35.
    member_uuids = {"FE35": "HUAWEI Technologies Co., Ltd"}
    services = ("FE35", "933E", "3BC8", "531E", "7553", "0300")
    assert lookup_member_vendor(services, member_uuids) is None
    assert lookup_name_vendor("steven的Mac") == "Apple, Inc."
    assert lookup_name_vendor("MAC address") is None
    # Genuine Huawei peripheral advertising FE35 alone still resolves.
    assert lookup_member_vendor(("FE35",), member_uuids) == "HUAWEI Technologies Co., Ltd"
    # Short Base64 tokens with + / = are also flagged as ephemeral noise.
    assert is_ephemeral_token_name("HAA2u1r+A+D/") is True
    assert is_ephemeral_token_name("KeychronK3Pro") is False


def test_unnamed_apple_clusters_do_not_mix_airtag_with_iphones() -> None:
    from diting.ble import merge_for_display

    airtag = _dev(
        identifier="at-1",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        type="AirTag",
        rssi_dbm=-66,
    )
    iphone1 = _dev(
        identifier="ip-1",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        device_class="iPhone",
        rssi_dbm=-65,
    )
    iphone2 = _dev(
        identifier="ip-2",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        device_class="iPhone",
        rssi_dbm=-68,
    )
    merged = merge_for_display([airtag, iphone1, iphone2])
    assert len(merged) == 2
    by_label = {(d.type, d.device_class): d.merged_count for d in merged}
    assert by_label == {("AirTag", None): 1, (None, "iPhone"): 2}


def test_ble_tui_vendor_aliases_services_dedupe_and_smoothed_rssi() -> None:
    from datetime import datetime, timezone

    from diting.tui.app import _ble_label_summary, _ble_row_line, _short_vendor

    assert lookup_name_vendor("sanag S8S Ultra") == "Sanag"
    assert lookup_name_vendor("Printer001") == "Printer (unknown)"
    assert _short_vendor("GuangDong Oppo Mobile Telecommunications Corp.,Ltd") == "OPPO"
    assert _short_vendor("vivo Mobile Communication Co., Ltd.") == "vivo"
    assert _short_vendor("Bose Corporation") == "Bose"

    bose = _dev(
        vendor="Bose Corporation",
        services=("FEBE",),
        rssi_dbm=-79,
        rssi_smooth=-85,
    )
    assert _ble_label_summary(bose) == ""
    row = _ble_row_line(bose, datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)).plain
    assert "-85" in row
    assert "-79" not in row
