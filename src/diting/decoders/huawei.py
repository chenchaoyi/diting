"""Huawei Nearby / HarmonyOS BLE service-data decoder (UUID ``0xFDEE``).

Huawei FreeBuds, wearables, and HarmonyOS devices advertise proprietary
nearby-discovery and ecosystem telemetry inside BLE service data under
Bluetooth SIG member UUID ``0xFDEE`` (assigned to Huawei Technologies Co., Ltd.).

Payload TLV offsets vary across FreeBuds / Watch / phone firmware revisions,
so this decoder stays conservative: it recognises the ``FDEE`` service frame,
surfaces the 3-byte frame header when present, and exposes the raw payload hex
for inspection without fabricating unverified battery or state claims.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_HUAWEI_FDEE_UUID = "FDEE"
_HUAWEI_CID = 0x027D


from .._ble_uuid import normalize_ble_uuid16 as _norm_short


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Huawei ``0xFDEE`` service-data and ``cid 0x027D`` manufacturer frames."""
    for uuid, hex_str in d.service_data:
        if _norm_short(uuid) != _HUAWEI_FDEE_UUID:
            continue
        try:
            blob = bytes.fromhex(hex_str)
        except ValueError:
            return None
        if not blob:
            return None
        out: dict[str, Any] = {
            "huawei.service_uuid": _HUAWEI_FDEE_UUID,
            "huawei.payload_hex": blob.hex(),
            "huawei.payload_len": len(blob),
        }
        if len(blob) >= 3:
            out["huawei.header_hex"] = blob[:3].hex()
        return out
    if d.vendor_id == _HUAWEI_CID and d.manufacturer_hex:
        try:
            blob = bytes.fromhex(d.manufacturer_hex)
        except ValueError:
            return None
        if len(blob) < 3:
            return None
        body = blob[2:]
        out = {
            "huawei.cid": "0x027d",
            "huawei.frame_type_hex": f"0x{body[0]:02x}",
            "huawei.payload_hex": body.hex(),
            "huawei.payload_len": len(body),
        }
        return out
    return None
