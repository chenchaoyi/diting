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


def _norm_short(uuid: str) -> str:
    u = uuid.upper().replace("-", "")
    if len(u) == 32 and u.endswith("00001000800000805F9B34FB") and u.startswith("0000"):
        return u[4:8]
    return u


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Huawei ``0xFDEE`` Nearby / HarmonyOS service-data frames."""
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
    return None
