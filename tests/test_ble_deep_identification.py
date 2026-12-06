"""Tests for ble-deep-identification decoders, SIG appearance table, and classifiers."""
from __future__ import annotations

from datetime import datetime, timezone

from diting.ble import (
    BLEDevice,
    detect_advertisement,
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
