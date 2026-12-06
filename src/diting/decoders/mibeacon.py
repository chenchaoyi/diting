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


def _normalize_uuid(raw: str) -> str:
    s = raw.upper().replace("-", "")
    if len(s) == 32 and s.endswith("00805F9B34FB") and s.startswith("0000"):
        return s[4:8]
    return s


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
    return out
