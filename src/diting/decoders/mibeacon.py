"""Xiaomi MiBeacon (service UUID 0xFE95) decoder.

Parses the standard MiBeacon v2–v5 header carried inside BLE service-data
under 16-bit UUID ``FE95``:

  bytes 0..1  frame_control (uint16 LE)
                bit 3 (0x0008): encrypted
                bit 4 (0x0010): MAC included
                bit 5 (0x0020): capability included
                bit 6 (0x0040): object included
                bits 12..15:    MiBeacon protocol version
  bytes 2..3  product_id (uint16 LE) → curated Mi/Mijia/Qingping/Aqara/Huami table
  byte  4     frame_counter (uint8)
  bytes 5..10 optional 6-byte device MAC (little-endian on wire) when bit 4 set

Product ID mappings come from the open Home Assistant ``xiaomi-ble`` /
``ble_monitor`` community catalog. Unknown product IDs still emit the raw
hex ID cleanly without guessing.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_MIBEACON_UUID = "FE95"
_FC_ENCRYPTED = 0x0008
_FC_MAC_INCLUDED = 0x0010
_FC_CAPABILITY_INCLUDED = 0x0020
_FC_OBJECT_INCLUDED = 0x0040
_CAP_IO_INCLUDED = 0x20

# Curated high-frequency Xiaomi / Mijia / Qingping / Aqara / Yeelight / Huami
# MiBeacon 16-bit Product IDs.
MIBEACON_PRODUCTS: dict[int, str] = {
    0x0098: "Mi Flora (HHCCJCY01)",
    0x01AA: "Mijia Thermometer (LYWSDCGQ)",
    0x02DF: "Mijia Formaldehyde Monitor (JQJCY01YM)",
    0x0347: "Qingping Temp & Humidity (CGG1)",
    0x03BC: "VegTrug Grow Care (GCLS002)",
    0x03DD: "Mijia Night Light 2 (MJYD02YL)",
    0x040A: "Mijia Mosquito Repellent (WX08ZM)",
    0x045B: "Mijia Thermometer 2 (LYWSD02)",
    0x0489: "Mijia Smart Toothbrush (T500)",
    0x055B: "Mijia Thermometer 2 (LYWSD03MMC)",
    0x0576: "Qingping Alarm Clock (CGD1)",
    0x06D3: "Mijia Door Lock (MJZNMS02LM)",
    0x07F6: "Mijia Night Light 2 (MJYD02YL-A)",
    0x0863: "Mijia Door/Window Sensor 2 (MCCGQ02HL)",
    0x098B: "Mijia Smart Door Lock Pro",
    0x098C: "Mijia Thermometer 3 (MJWSD05MMC)",
    0x0997: "Mijia Smoke Detector (JTYJGD03MI)",
    0x0A83: "Qingping Air Monitor Lite (CGDN1)",
    0x0A8D: "Mijia Motion Sensor 2 (RTCGQ02LM)",
    0x0B48: "Qingping Temp & Humidity (CGG1-M)",
    0x0C3C: "Mijia Thermometer (CGC1)",
    0x0DBB: "Mijia Smart Door Lock E",
    0x0E39: "Xiaomi Smart Band 6",
    0x0F1C: "Mijia Smart Kettle",
    0x10B5: "Qingping Temp & Humidity (CGDK2)",
    0x1203: "Mijia Smart Door Lock 1S",
    0x16E4: "Mijia Thermometer 3 Mini",
    0x18E3: "Xiaomi Smart Band 7",
    0x19C3: "Xiaomi Smart Band 8",
    0x1C3A: "Xiaomi Smart Band 9",
    0x203D: "Mijia Wireless Switch (WXKG01LM)",
    0x2444: "Mijia Water Leak Sensor (SJWS01LM)",
    0x2832: "Mijia Temp & Humidity Clock (LYWSD02MMC)",
    0x2B25: "Mijia Smart Door Lock 2",
    0x3399: "Qingping Motion & Light (CGPR1)",
    0x38BB: "Yeelight Dimmer (YLKG07YL)",
    0x4683: "Yeelight Bedside Lamp",
    0x4F59: "Qingping E-Ink Thermometer (CGDK3)",
    0x5808: "Qingping Temp & Humidity Lite (CGG3)",
}


from .._ble_uuid import normalize_ble_uuid16 as _normalize_uuid


def _fe95_bytes(service_data: tuple[tuple[str, str], ...]) -> bytes | None:
    for uuid, hex_body in service_data:
        if _normalize_uuid(uuid) != _MIBEACON_UUID:
            continue
        try:
            return bytes.fromhex(hex_body)
        except ValueError:
            return None
    return None


def mibeacon_model_from_service_data(
    service_data: tuple[tuple[str, str], ...] | dict[str, str] | None,
) -> str | None:
    """Return curated MiBeacon product model name if service_data carries FE95."""
    pairs: tuple[tuple[str, str], ...]
    if isinstance(service_data, dict):
        pairs = tuple(
            (k, v)
            for k, v in service_data.items()
            if isinstance(k, str) and isinstance(v, str)
        )
    elif isinstance(service_data, tuple):
        pairs = service_data
    else:
        return None
    b = _fe95_bytes(pairs)
    if b is None or len(b) < 4:
        return None
    product_id = int.from_bytes(b[2:4], "little")
    return MIBEACON_PRODUCTS.get(product_id)


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Xiaomi MiBeacon (FE95) service-data header."""
    b = _fe95_bytes(d.service_data)
    if b is None or len(b) < 5:
        return None
    fc = int.from_bytes(b[0:2], "little")
    product_id = int.from_bytes(b[2:4], "little")
    frame_seq = b[4]
    version = (fc >> 12) & 0x0F
    encrypted = bool(fc & _FC_ENCRYPTED)
    out: dict[str, Any] = {
        "mibeacon.version": version,
        "mibeacon.product_id": f"0x{product_id:04x}",
        "mibeacon.frame_seq": frame_seq,
        "mibeacon.encrypted": encrypted,
    }
    model = MIBEACON_PRODUCTS.get(product_id)
    if model:
        out["mibeacon.model"] = model
    if (fc & _FC_MAC_INCLUDED) and len(b) >= 11:
        mac = b[5:11][::-1]
        out["mibeacon.mac"] = ":".join(f"{x:02x}" for x in mac)
    # Decode plaintext MiBeacon object payloads when present and unencrypted.
    if not encrypted and (fc & _FC_OBJECT_INCLUDED):
        pos = 5
        if fc & _FC_MAC_INCLUDED:
            pos += 6
        if fc & _FC_CAPABILITY_INCLUDED:
            if pos < len(b):
                cap = b[pos]
                pos += 1
                if (cap & _CAP_IO_INCLUDED) and pos + 2 <= len(b):
                    pos += 2
        while pos + 3 <= len(b):
            obj_id = int.from_bytes(b[pos : pos + 2], "little")
            obj_len = b[pos + 2]
            val_start = pos + 3
            val_end = val_start + obj_len
            if val_end > len(b) or obj_len == 0:
                break
            val = b[val_start:val_end]
            if obj_id == 0x1004 and obj_len == 2:
                out["mibeacon.temperature_c"] = round(
                    int.from_bytes(val, "little", signed=True) / 10.0, 1
                )
            elif obj_id == 0x1006 and obj_len == 2:
                out["mibeacon.humidity_pct"] = round(
                    int.from_bytes(val, "little") / 10.0, 1
                )
            elif obj_id == 0x100D and obj_len == 4:
                out["mibeacon.temperature_c"] = round(
                    int.from_bytes(val[0:2], "little", signed=True) / 10.0, 1
                )
                out["mibeacon.humidity_pct"] = round(
                    int.from_bytes(val[2:4], "little") / 10.0, 1
                )
            elif obj_id == 0x100A and obj_len == 1:
                out["mibeacon.battery_pct"] = val[0]
            elif obj_id == 0x1007 and obj_len == 3:
                out["mibeacon.illuminance_lux"] = int.from_bytes(val, "little")
            elif obj_id == 0x1008 and obj_len == 1:
                out["mibeacon.moisture_pct"] = val[0]
            elif obj_id == 0x1009 and obj_len == 2:
                out["mibeacon.conductivity_us_cm"] = int.from_bytes(val, "little")
            elif obj_id == 0x000F and obj_len >= 3:
                # Motion-detected event carrying a 3-byte uint24 lux reading.
                out["mibeacon.motion"] = True
                out["mibeacon.illuminance_lux"] = int.from_bytes(val[:3], "little")
            elif obj_id == 0x1017 and obj_len >= 4:
                # Idle time without motion (uint32 seconds).
                idle_s = int.from_bytes(val[:4], "little")
                out["mibeacon.no_motion_s"] = idle_s
                out["mibeacon.motion"] = idle_s == 0
            elif obj_id == 0x1019 and obj_len == 1:
                if val[0] == 0:
                    out["mibeacon.door_open"] = True
                elif val[0] == 1:
                    out["mibeacon.door_open"] = False
                elif val[0] == 2:
                    # Xiaomi MCCGQ02HL: 0x02 = left open past timeout (still open).
                    out["mibeacon.door_open"] = True
                    out["mibeacon.door_timeout"] = True
            pos = val_end
    return out
