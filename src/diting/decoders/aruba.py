"""HPE / Aruba Networks BLE beacon decoder (company ID ``0x011B``).

HPE Aruba enterprise Wi-Fi access points and IoT sensors broadcast
manufacturer-specific BLE advertisements under Bluetooth SIG company ID
``0x011B`` (283 decimal, little-endian ``1b 01`` on the wire). Subtype byte
``0x08`` immediately following the company ID denotes Aruba AP / sensor
telemetry frames (as documented in HPE Aruba AOS IoT Transport guides and
``reelyActive/barnowl-aruba``).

To stay strictly honest about proprietary payload fields, this decoder
parses only the documented header (company ID + subtype byte) and exposes
the remaining bytes as lowercase hex without inventing unverified field names.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_ARUBA_CID = 0x011B
_SUBTYPE_AP_BEACON = 0x08


@register
def decode(d: BLEDevice) -> dict[str, Any] | None:
    """Decode HPE Aruba ``0x011B`` manufacturer-data frames."""
    if d.vendor_id != _ARUBA_CID or not d.manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(d.manufacturer_hex)
    except ValueError:
        return None
    if len(blob) < 2:
        return None
    out: dict[str, Any] = {"aruba.cid": f"0x{_ARUBA_CID:04x}"}
    if len(blob) == 2:
        out["aruba.body_hex"] = ""
        out["aruba.body_len"] = 0
        return out
    subtype = blob[2]
    out["aruba.subtype"] = f"0x{subtype:02x}"
    if subtype == _SUBTYPE_AP_BEACON:
        out["aruba.frame"] = "aruba_ap_beacon"
    body = blob[3:]
    out["aruba.body_hex"] = body.hex()
    out["aruba.body_len"] = len(body)
    return out
