"""Samsung BLE Continuity / Ecosystem manufacturer-data decoder (``0x0075``).

Samsung Galaxy phones, watches, earbuds, tablets, and SmartTags broadcast
proprietary ecosystem advertisements under Bluetooth SIG company ID ``0x0075``
(117 decimal, little-endian ``75 00``). Frame type byte ``0x42`` (documented
in Kismet, Wireshark, and ``advlib``) identifies Samsung's Multi-Control /
Continuity ecosystem packets (auto-switch, proximity, SmartThings).

This decoder surfaces the documented company ID and frame-type byte alongside
the raw remaining body hex without fabricating unstable bit-level claims.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_SAMSUNG_CID = 0x0075
_FRAME_CONTINUITY = 0x42


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Samsung ``0x0075`` manufacturer-data frames."""
    if d.vendor_id != _SAMSUNG_CID or not d.manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(d.manufacturer_hex)
    except ValueError:
        return None
    if len(blob) < 2:
        return None
    out: dict[str, Any] = {"samsung.cid": f"0x{_SAMSUNG_CID:04x}"}
    if len(blob) == 2:
        out["samsung.body_hex"] = ""
        out["samsung.body_len"] = 0
        return out
    frame_type = blob[2]
    out["samsung.frame_type_hex"] = f"0x{frame_type:02x}"
    if frame_type == _FRAME_CONTINUITY:
        out["samsung.frame"] = "continuity"
    body = blob[3:]
    out["samsung.body_hex"] = body.hex()
    out["samsung.body_len"] = len(body)
    return out
