"""CSA Matter BLE commissioning (service UUID 0xFFF6) decoder.

Official Matter Core Specification §5.4.2.5.6:
  byte  0     opcode (0x00 = commissionable)
  bytes 1..2  uint16 LE: bits 0..11 = discriminator, bits 12..15 = version
  bytes 3..4  uint16 LE: Vendor ID (VID)
  bytes 5..6  uint16 LE: Product ID (PID)
  byte  7     flags
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_MATTER_UUID = "FFF6"


def _normalize_uuid(raw: str) -> str:
    s = raw.upper().replace("-", "")
    if len(s) == 32 and s.endswith("00805F9B34FB") and s.startswith("0000"):
        return s[4:8]
    return s


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Matter BLE commissioning service data (FFF6)."""
    raw_bytes: bytes | None = None
    for uuid, hex_body in d.service_data:
        if _normalize_uuid(uuid) != _MATTER_UUID:
            continue
        try:
            raw_bytes = bytes.fromhex(hex_body)
        except ValueError:
            return None
        break
    if raw_bytes is None or len(raw_bytes) < 7:
        return None
    opcode = raw_bytes[0]
    disc_ver = int.from_bytes(raw_bytes[1:3], "little")
    discriminator = disc_ver & 0x0FFF
    version = (disc_ver >> 12) & 0x0F
    vendor_id = int.from_bytes(raw_bytes[3:5], "little")
    product_id = int.from_bytes(raw_bytes[5:7], "little")
    return {
        "matter.opcode": opcode,
        "matter.version": version,
        "matter.discriminator": discriminator,
        "matter.vendor_id": f"0x{vendor_id:04x}",
        "matter.product_id": f"0x{product_id:04x}",
    }
