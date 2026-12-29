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
# Full BTHome v2 sensor + binary sensor table so unknown/trailing objects
# in Shelly BLU and multi-sensor frames do not abort parsing mid-payload.
_OBJECTS: dict[int, tuple[int, str, bool, float]] = {
    0x00: (1, "packet_id", False, 1.0),
    0x01: (1, "battery_pct", False, 1.0),
    0x02: (2, "temperature_c", True, 0.01),
    0x03: (2, "humidity_pct", False, 0.01),
    0x04: (3, "pressure_hpa", False, 0.01),
    0x05: (3, "illuminance_lux", False, 0.01),
    0x06: (2, "mass_kg", False, 0.01),
    0x07: (2, "mass_lb", False, 0.01),
    0x08: (2, "dewpoint_c", True, 0.01),
    0x09: (1, "count", False, 1.0),
    0x0A: (3, "energy_kwh", False, 0.001),
    0x0B: (3, "power_w", False, 0.01),
    0x0C: (2, "voltage_v", False, 0.001),
    0x0D: (2, "pm25_ug_m3", False, 1.0),
    0x0E: (2, "pm10_ug_m3", False, 1.0),
    0x0F: (1, "generic_boolean", False, 1.0),
    0x10: (1, "power_on", False, 1.0),
    0x11: (1, "opening", False, 1.0),
    0x12: (2, "co2_ppm", False, 1.0),
    0x13: (2, "tvoc_ug_m3", False, 1.0),
    0x14: (2, "moisture_pct", False, 0.01),
    0x15: (1, "battery_low", False, 1.0),
    0x16: (1, "battery_charging", False, 1.0),
    0x17: (1, "carbon_monoxide", False, 1.0),
    0x18: (1, "cold", False, 1.0),
    0x19: (1, "connectivity", False, 1.0),
    0x1A: (1, "door", False, 1.0),
    0x1B: (1, "garage_door", False, 1.0),
    0x1C: (1, "gas", False, 1.0),
    0x1D: (1, "heat", False, 1.0),
    0x1E: (1, "light", False, 1.0),
    0x1F: (1, "lock", False, 1.0),
    0x20: (1, "moisture_detected", False, 1.0),
    0x21: (1, "motion", False, 1.0),
    0x22: (1, "moving", False, 1.0),
    0x23: (1, "occupancy", False, 1.0),
    0x24: (1, "plug", False, 1.0),
    0x25: (1, "presence", False, 1.0),
    0x26: (1, "problem", False, 1.0),
    0x27: (1, "running", False, 1.0),
    0x28: (1, "safety", False, 1.0),
    0x29: (1, "smoke", False, 1.0),
    0x2A: (1, "sound", False, 1.0),
    0x2B: (1, "tamper", False, 1.0),
    0x2C: (1, "vibration", False, 1.0),
    0x2D: (1, "window", False, 1.0),
    0x2E: (1, "humidity_pct", False, 1.0),
    0x2F: (1, "moisture_pct", False, 1.0),
    0x3A: (1, "button", False, 1.0),
    0x3C: (2, "dimmer", False, 1.0),
    0x3D: (2, "count", False, 1.0),
    0x3E: (4, "count", False, 1.0),
    0x3F: (2, "rotation_deg", True, 0.1),
    0x40: (2, "distance_mm", False, 1.0),
    0x41: (2, "distance_m", False, 0.1),
    0x42: (3, "duration_s", False, 0.001),
    0x43: (2, "current_a", False, 0.001),
    0x44: (2, "speed_m_s", False, 0.01),
    0x45: (2, "temperature_c", True, 0.1),
    0x46: (1, "uv_index", False, 0.1),
    0x47: (2, "volume_l", False, 0.1),
    0x48: (2, "volume_ml", False, 1.0),
    0x49: (2, "volume_flow_rate", False, 0.001),
    0x4A: (2, "voltage_v", False, 0.1),
    0x4B: (3, "gas_m3", False, 0.001),
    0x4C: (4, "gas_m3", False, 0.001),
    0x4D: (4, "energy_kwh", False, 0.001),
    0x4E: (4, "volume_l", False, 0.001),
    0x4F: (4, "water_l", False, 0.001),
    0x50: (4, "timestamp", False, 1.0),
    0x51: (2, "acceleration_m_s2", False, 0.001),
    0x52: (2, "gyroscope_deg_s", False, 0.001),
    0x55: (4, "volume_storage_l", False, 0.001),
    0x56: (4, "conductivity_us_cm", False, 1.0),
    0x57: (1, "temperature_c", True, 1.0),
    0x58: (1, "temperature_c", True, 0.35),
    0x59: (1, "count", True, 1.0),
    0x5A: (2, "count", True, 1.0),
    0x5B: (4, "count", True, 1.0),
    0x5C: (4, "power_w", True, 0.01),
    0x5D: (2, "current_a", True, 0.001),
    0x5E: (1, "direction_deg", False, 0.01),
    0x5F: (2, "precipitation_mm", False, 0.1),
    0x60: (1, "channel", False, 1.0),
}
# Variable-length BTHome v2 objects (0x53 = text, 0x54 = raw): 1-byte length prefix.
_VARLEN_OBJECTS: dict[int, str] = {
    0x53: "text",
    0x54: "raw_hex",
}


from .._ble_uuid import normalize_ble_uuid16 as _normalize_uuid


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
        var_key = _VARLEN_OBJECTS.get(obj_id)
        if var_key is not None:
            if i + 2 > len(raw_bytes):
                break
            vlen = raw_bytes[i + 1]
            if i + 2 + vlen > len(raw_bytes):
                break
            chunk = raw_bytes[i + 2 : i + 2 + vlen]
            if var_key == "text":
                out["bthome.text"] = chunk.decode("utf-8", errors="replace")
            else:
                out["bthome.raw_hex"] = chunk.hex()
            i += 2 + vlen
            continue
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
