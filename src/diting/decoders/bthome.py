"""BTHome v2 (service UUID 0xFCD2) open smart-home sensor decoder.

Official spec: https://bthome.io/format/
  byte 0  device_info:
            bit 0:    encrypted
            bit 2:    trigger-based
            bits 5-7: version (must be 2)
  bytes 1.. TLV object stream when unencrypted.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_BTHOME_UUID = "FCD2"

# Standard fixed-size BTHome v2 object definitions: (byte_len, key, signed, scale).
_OBJECTS: dict[int, tuple[int, str, bool, float]] = {
    0x00: (1, "packet_id", False, 1.0),
    0x01: (1, "battery_pct", False, 1.0),
    0x02: (2, "temperature_c", True, 0.01),
    0x03: (2, "humidity_pct", False, 0.01),
    0x04: (3, "pressure_hpa", False, 0.01),
    0x05: (3, "illuminance_lux", False, 0.01),
    0x06: (2, "mass_kg", False, 0.01),
    0x0A: (3, "energy_kwh", False, 0.001),
    0x0B: (3, "power_w", False, 0.01),
    0x0C: (2, "voltage_v", False, 0.001),
    0x10: (1, "power_on", False, 1.0),
    0x11: (1, "opening", False, 1.0),
    0x12: (2, "co2_ppm", False, 1.0),
    0x13: (2, "tvoc_ug_m3", False, 1.0),
    0x14: (2, "moisture_pct", False, 0.01),
    0x21: (1, "motion", False, 1.0),
    0x2D: (1, "window", False, 1.0),
    0x2E: (1, "humidity_pct", False, 1.0),
    0x2F: (1, "moisture_pct", False, 1.0),
    0x3A: (1, "button", False, 1.0),
    0x3F: (2, "rotation_deg", True, 0.1),
    0x40: (2, "distance_mm", False, 1.0),
    0x41: (2, "distance_m", False, 0.1),
    0x42: (3, "duration_s", False, 0.001),
    0x43: (2, "current_a", False, 0.001),
    0x44: (2, "speed_m_s", False, 0.01),
    0x45: (2, "temperature_c", True, 0.1),
}


def _normalize_uuid(raw: str) -> str:
    s = raw.upper().replace("-", "")
    if len(s) == 32 and s.endswith("00805F9B34FB") and s.startswith("0000"):
        return s[4:8]
    return s


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode BTHome v2 (FCD2) service-data payload."""
    raw_bytes: bytes | None = None
    for uuid, hex_body in d.service_data:
        if _normalize_uuid(uuid) != _BTHOME_UUID:
            continue
        try:
            raw_bytes = bytes.fromhex(hex_body)
        except ValueError:
            return None
        break
    if raw_bytes is None or len(raw_bytes) < 2:
        return None
    info = raw_bytes[0]
    version = (info >> 5) & 0x07
    if version != 2:
        return None
    encrypted = bool(info & 0x01)
    trigger = bool(info & 0x04)
    out: dict[str, Any] = {
        "bthome.version": 2,
        "bthome.encrypted": encrypted,
        "bthome.trigger_based": trigger,
    }
    if encrypted:
        return out
    i = 1
    while i < len(raw_bytes):
        obj_id = raw_bytes[i]
        spec = _OBJECTS.get(obj_id)
        if spec is None:
            break
        size, key, signed, scale = spec
        if i + 1 + size > len(raw_bytes):
            break
        val = int.from_bytes(raw_bytes[i + 1 : i + 1 + size], "little", signed=signed)
        out[f"bthome.{key}"] = round(val * scale, 3) if scale != 1.0 else val
        i += 1 + size
    return out
