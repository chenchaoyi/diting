"""Google Fast Pair (service UUID 0xFE2C) decoder.

Official Google Fast Pair BLE advertising spec:
  * Discoverable pairing mode: exact 3-byte service data containing the
    24-bit Model ID (big-endian), e.g. ``060000`` → Google Pixel Buds.
  * Not-discoverable mode: >= 2 bytes starting with version/flags byte ``0x00``
    followed by length-type fields (Account Key Filter, optional battery).
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_FAST_PAIR_UUID = "FE2C"

# Curated popular Google Fast Pair 24-bit Model IDs (uppercase 6-char hex).
FAST_PAIR_MODELS: dict[str, str] = {
    "060000": "Google Pixel Buds",
    "000006": "Google Pixel Buds",
    "30018E": "Google Pixel Buds A-Series",
    "718FA4": "Google Pixel Buds Pro",
    "D446A7": "Google Pixel Buds Pro 2",
    "F00000": "Bose QuietComfort 35 II",
    "CD8256": "Bose NC 700",
    "00C95C": "Sony WF-1000X",
    "2D7A23": "Sony WF-1000XM4",
    "821F66": "Sony WH-1000XM4",
    "D5BC6B": "Sony WH-1000XM5",
    "0E30C3": "Sony WF-1000XM5",
    "F52494": "JBL Tune 225TWS",
    "72EF8D": "Razer Hammerhead TWS",
    "A26A18": "Nothing Ear (2)",
    "1E89A7": "Anker Soundcore Liberty 4",
    "0577B1": "Beats Studio Buds",
    "6EDAF7": "OnePlus Buds Pro 2",
}


def _normalize_uuid(raw: str) -> str:
    s = raw.upper().replace("-", "")
    if len(s) == 32 and s.endswith("00805F9B34FB") and s.startswith("0000"):
        return s[4:8]
    return s


def _fe2c_bytes(service_data: tuple[tuple[str, str], ...]) -> bytes | None:
    for uuid, hex_body in service_data:
        if _normalize_uuid(uuid) != _FAST_PAIR_UUID:
            continue
        try:
            return bytes.fromhex(hex_body)
        except ValueError:
            return None
    return None


def fast_pair_model_from_service_data(
    service_data: tuple[tuple[str, str], ...] | dict[str, str] | None,
) -> str | None:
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
    b = _fe2c_bytes(pairs)
    if b is None or len(b) != 3:
        return None
    return FAST_PAIR_MODELS.get(b.hex().upper())


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode Google Fast Pair (FE2C) service-data payload."""
    b = _fe2c_bytes(d.service_data)
    if b is None or len(b) < 2:
        return None
    if len(b) == 3:
        model_id = b.hex().upper()
        out: dict[str, Any] = {
            "fast_pair.mode": "discoverable",
            "fast_pair.model_id": f"0x{model_id.lower()}",
        }
        model = FAST_PAIR_MODELS.get(model_id)
        if model:
            out["fast_pair.model"] = model
        return out
    return {
        "fast_pair.mode": "account_key_filter",
        "fast_pair.flags_hex": f"0x{b[0]:02x}",
        "fast_pair.body_len": len(b),
    }
