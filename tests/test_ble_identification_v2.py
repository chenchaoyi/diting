"""Tests for BLE Identification v2 decoders, classifications, and token heuristics."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from diting.ble import (
    BLEDevice,
    _infer_device_class_from_name,
    detect_advertisement,
    is_ephemeral_token_name,
    lookup_name_vendor,
)
from diting.decoders import decode_all


def _dev(
    *,
    name: str | None = None,
    vendor: str | None = None,
    vendor_id: int | None = None,
    services: tuple[str, ...] = (),
    manufacturer_hex: str | None = None,
    service_data: tuple[tuple[str, str], ...] = (),
) -> BLEDevice:
    now = datetime(2026, 12, 8, 3, 0, 0, tzinfo=timezone.utc)
    return BLEDevice(
        identifier="00000000-0000-0000-0000-000000000001",
        name=name,
        vendor=vendor,
        vendor_id=vendor_id,
        services=services,
        rssi_dbm=-60,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=1,
        manufacturer_hex=manufacturer_hex,
        service_data=service_data,
    )


def test_airpods_pro_3_and_apple_continuity_0x1c() -> None:
    mhex_ap3 = "4c00071901272020874903000000000000000000000000000000000000"
    dec = decode_all(_dev(vendor_id=0x004C, manufacturer_hex=mhex_ap3))
    assert dec["apple_proximity.model_id"] == "0x2720"
    assert dec["apple_proximity.model"] == "AirPods Pro 3"
    assert detect_advertisement({
        "manufacturer_id": 0x004C,
        "manufacturer_hex": mhex_ap3,
    }) == ("AirPods Pro 3", None)

    assert detect_advertisement({
        "manufacturer_id": 0x004C,
        "manufacturer_hex": "4c001c09293bab9ad43c3f3676",
    }) == ("Apple Continuity", None)


def test_aruba_ap_beacon_decoder_and_classification() -> None:
    mhex = "1b0108e52ffd034c201841868301000089440000ff"
    dec = decode_all(_dev(vendor_id=0x011B, manufacturer_hex=mhex))
    assert dec["aruba.cid"] == "0x011b"
    assert dec["aruba.subtype"] == "0x08"
    assert dec["aruba.frame"] == "aruba_ap_beacon"
    assert dec["aruba.body_len"] == 18
    assert "mfg.cid" not in dec

    assert detect_advertisement({
        "manufacturer_id": 0x011B,
        "manufacturer_hex": mhex,
    }) == ("Aruba AP beacon", "Access Point")
    assert detect_advertisement({
        "manufacturer_id": 0x011B,
        "manufacturer_hex": "1b0101deadbeef",
    }) == ("Aruba beacon", "Access Point")

    # Malformed / truncated inputs abstain cleanly
    assert decode_all(_dev(vendor_id=0x011B, manufacturer_hex="zz")) == {}
    assert decode_all(_dev(vendor_id=0x011B, manufacturer_hex="1b")) == {}


def test_huawei_fdee_decoder_and_classification() -> None:
    payload = "010203df0c0100016705034bab6464f2900880"
    dec = decode_all(_dev(service_data=(("FDEE", payload),)))
    assert dec == {
        "huawei.service_uuid": "FDEE",
        "huawei.header_hex": "010203",
        "huawei.payload_hex": payload,
        "huawei.payload_len": 19,
    }
    assert detect_advertisement({"service_data": {"FDEE": payload}}) == (
        "Huawei Nearby",
        None,
    )
    assert decode_all(_dev(service_data=(("FDEE", "not-hex"),))) == {}


def test_samsung_continuity_decoder_and_smarttag_precedence() -> None:
    mhex = "7500420401206f190f0002013f"
    dec = decode_all(_dev(vendor_id=0x0075, manufacturer_hex=mhex))
    assert dec["samsung.cid"] == "0x0075"
    assert dec["samsung.frame_type_hex"] == "0x42"
    assert dec["samsung.frame"] == "continuity"
    assert dec["samsung.body_len"] == 10
    assert "mfg.cid" not in dec

    assert detect_advertisement({
        "manufacturer_id": 0x0075,
        "manufacturer_hex": mhex,
    }) == ("Samsung Continuity", None)
    # SmartTag (FD5A) takes precedence over generic 0x42 Continuity
    assert detect_advertisement({
        "manufacturer_id": 0x0075,
        "manufacturer_hex": mhex,
        "service_uuids": ["FD5A"],
    }) == ("SmartTag", None)


@pytest.mark.parametrize(
    ("raw_obj", "expected"),
    [
        (
            {"service_uuids": ["180A", "5A310100-0000-0000-0000-000000000000"]},
            ("Amazfit / Zepp", "Wearable"),
        ),
        (
            {"service_data": {"FD2D": "010141003f07"}},
            ("Xiaomi HyperOS", None),
        ),
        (
            {"service_uuids": ["FDAA"]},
            ("Xiaomi HyperOS", None),
        ),
        (
            {"service_uuids": ["FEBE"]},
            ("Bose audio", "Audio"),
        ),
        (
            {"manufacturer_id": 0x065A, "manufacturer_hex": "5a061500505e"},
            ("Marshall audio", "Audio"),
        ),
        (
            {"manufacturer_id": 0x012D, "manufacturer_hex": "2d01130001a6"},
            ("Sony audio", "Audio"),
        ),
        (
            {"service_uuids": ["FDCE"]},
            ("Sennheiser audio", "Audio"),
        ),
        (
            {"manufacturer_id": 0x0087, "manufacturer_hex": "87001223"},
            ("Garmin wearable", "Wearable"),
        ),
        (
            {"manufacturer_id": 0x079A, "manufacturer_hex": "9a07af302b14"},
            ("OPPO Nearby", None),
        ),
    ],
)
def test_ecosystem_and_single_category_classifications(
    raw_obj: dict[str, object],
    expected: tuple[str, str | None],
) -> None:
    assert detect_advertisement(raw_obj) == expected


def test_digitless_base64_ephemeral_tokens_and_name_heuristics() -> None:
    # Real office 25-char all-letter Base64 app token
    assert is_ephemeral_token_name("NGMeaxtVLKxpmRUpUWHEVroTw") is True
    # Normal CamelCase names and vendor-serial names are preserved
    assert is_ephemeral_token_name("ConferenceRoomSpeaker") is False
    assert is_ephemeral_token_name("BOE_d49e3b416bd9") is False
    assert is_ephemeral_token_name("HUAWEI_Watch_GT4_1234") is False

    assert lookup_name_vendor("Bowie WM01") == "Baseus"
    assert lookup_name_vendor("EDIFIER BLE") == "Edifier"
    assert lookup_name_vendor("Chaoyi Chen’s Trackpad") == "Apple, Inc."
    assert _infer_device_class_from_name("steven的Mac") == "Mac"
    assert _infer_device_class_from_name("Bowie WM01") == "Audio"
    assert _infer_device_class_from_name("EDIFIER BLE") == "Audio"


def test_zh_i18n_new_device_classes() -> None:
    from diting.i18n import _ZH

    assert _ZH["Wearable"] == "穿戴设备"
    assert _ZH["Access Point"] == "无线 AP"
    assert _ZH["Audio"] == "音频"
    assert _ZH["Mac"] == "Mac"
