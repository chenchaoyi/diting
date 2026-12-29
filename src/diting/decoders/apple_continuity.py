"""Apple Continuity subtype byte-level decoder.

Apple's Continuity protocol multiplexes several subtypes inside the
manufacturer-data field for company ID 0x004C. The helper already
labels the first subtype byte (``type``) and, for type 0x10
specifically, extracts the device-class nibble. This module unpacks
the rest of the payload bytes for the subtypes we care about most:

  * 0x10 Nearby Info — every iPhone / iPad / Mac / Apple TV /
    HomePod broadcasts this; carries the status byte, OS-and-class
    byte, and a short AppleID hash.
  * 0x12 Find My target — short form (2-byte payload: status +
    hint byte). The long form (25-byte public key broadcast) is
    out of scope here; we'd never decode the rotating EC key.
  * 0x0C Handoff — clipboard-present flag, sequence counter, GCM
    auth tag, and 10-byte encrypted activity ID.

**Important caveat**: bit-level semantics inside the status / flag
bytes shift between iOS major versions (the various
reverse-engineering writeups disagree even within one iOS release).
This decoder surfaces the raw bytes with mechanical labels rather
than claiming Apple-internal flag interpretations. The user can
inspect, compare across rows, and form their own pattern theories
without us baking a wrong claim into the UI.

Output keys are ``nearby_info.*``, ``find_my.*``, ``handoff.*``.
"""
from __future__ import annotations

from typing import Any

from ..ble import BLEDevice
from . import register

_APPLE_CID = 0x004C
_TYPE_HOMEKIT = 0x06
_TYPE_PROXIMITY_PAIRING = 0x07
_TYPE_AIRPLAY_TARGET = 0x09
_TYPE_HANDOFF = 0x0C
_TYPE_NEARBY_INFO = 0x10
_TYPE_FIND_MY = 0x12

_HOMEKIT_CATEGORIES: dict[int, str] = {
    1: "Other",
    2: "Bridge",
    3: "Fan",
    4: "Garage Door",
    5: "Lightbulb",
    6: "Door Lock",
    7: "Outlet",
    8: "Switch",
    9: "Thermostat",
    10: "Sensor",
    11: "Security System",
    12: "Door",
    13: "Window",
    14: "Window Covering",
    15: "Programmable Switch",
    17: "IP Camera",
    18: "Video Doorbell",
    19: "Air Purifier",
    20: "Heater",
    21: "Air Conditioner",
    22: "Humidifier",
    23: "Dehumidifier",
    26: "Speaker",
    28: "Sprinkler",
    29: "Faucet",
    31: "Television",
    32: "Remote",
    33: "Router",
}

# Apple Continuity 0x07 Proximity Pairing 2-byte big-endian Model IDs
# (sourced from furiousMAC/continuity & open AirPods/Beats registries).
APPLE_PROXIMITY_MODELS: dict[int, str] = {
    0x0220: "AirPods (1st gen)",
    0x0F20: "AirPods (2nd gen)",
    0x1320: "AirPods (3rd gen)",
    0x1920: "AirPods 4",
    0x1B20: "AirPods 4 (ANC)",
    0x0E20: "AirPods Pro",
    0x1420: "AirPods Pro 2",
    0x2420: "AirPods Pro 2 (USB-C)",
    0x2720: "AirPods Pro 3",
    0x0A20: "AirPods Max",
    0x1F20: "AirPods Max (USB-C)",
    0x0320: "Powerbeats3",
    0x0520: "BeatsX",
    0x0620: "Beats Solo3",
    0x0920: "Beats Studio3",
    0x0B20: "Powerbeats Pro",
    0x1D20: "Powerbeats Pro 2",
    0x0C20: "Beats Solo Pro",
    0x1020: "Beats Flex",
    0x1120: "Beats Studio Buds",
    0x1220: "Beats Fit Pro",
    0x1620: "Beats Studio Buds+",
    0x1720: "Beats Studio Pro",
    0x2620: "Beats Solo 4",
    0x2820: "Beats Solo Buds",
}


_SINGLE_BATTERY_MODELS: frozenset[int] = frozenset({
    0x0A20,  # AirPods Max
    0x1F20,  # AirPods Max (USB-C)
    0x0320,  # Powerbeats3
    0x0520,  # BeatsX
    0x0620,  # Beats Solo3
    0x0920,  # Beats Studio3
    0x0C20,  # Beats Solo Pro
    0x1020,  # Beats Flex
    0x1720,  # Beats Studio Pro
    0x2620,  # Beats Solo 4
})


def apple_proximity_model_from_bytes(mfg_bytes: bytes) -> str | None:
    """Return exact AirPods/Beats model name from a Continuity 0x07 frame."""
    i = 2
    while i + 1 < len(mfg_bytes):
        subtype = mfg_bytes[i]
        length = mfg_bytes[i + 1]
        start = i + 2
        end = start + length
        if end > len(mfg_bytes):
            break
        if subtype == _TYPE_PROXIMITY_PAIRING and length >= 3:
            model_id = (mfg_bytes[start + 1] << 8) | mfg_bytes[start + 2]
            return APPLE_PROXIMITY_MODELS.get(model_id)
        i = end
    return None


def _continuity_payload(d: BLEDevice, expected_type: int) -> bytes | None:
    """Return the payload bytes of the FIRST Continuity subframe whose
    type matches ``expected_type``, or None if not present.

    Apple's Continuity layers subtypes back-to-back inside one
    manufacturer-data field (Nearby Info often follows Handoff in the
    same packet). Walk the (type, length, payload) records starting
    after the 2-byte company-ID prefix; stop when we find the type or
    fall off the end.
    """
    if d.vendor_id != _APPLE_CID:
        return None
    if not d.manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(d.manufacturer_hex)
    except ValueError:
        return None
    # Skip the 2-byte cid prefix.
    i = 2
    while i + 1 < len(blob):
        subtype = blob[i]
        length = blob[i + 1]
        start = i + 2
        end = start + length
        if end > len(blob):
            break
        if subtype == expected_type:
            return blob[start:end]
        i = end
    return None


def _battery_nibble_pct(nibble: int) -> int | None:
    return nibble * 10 if 0 <= nibble <= 10 else None


@register
def decode_proximity_pairing(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Continuity Proximity Pairing (0x07) — AirPods & Beats model + battery."""
    payload = _continuity_payload(d, _TYPE_PROXIMITY_PAIRING)
    if payload is None or len(payload) < 3:
        return None
    model_id = (payload[1] << 8) | payload[2]
    out: dict[str, Any] = {
        "apple_proximity.model_id": f"0x{model_id:04x}",
    }
    model = APPLE_PROXIMITY_MODELS.get(model_id)
    if model:
        out["apple_proximity.model"] = model
    is_single_battery = model_id in _SINGLE_BATTERY_MODELS
    if len(payload) >= 6:
        status = payload[3]
        lr_byte = payload[4]
        case_chg = payload[5]
        # Bit 5 of status indicates whether left/right nibbles are flipped.
        flipped = (status & 0x20) == 0
        hi = (lr_byte >> 4) & 0x0F
        lo = lr_byte & 0x0F
        left_raw, right_raw = (lo, hi) if flipped else (hi, lo)
        left_pct = _battery_nibble_pct(left_raw)
        right_pct = _battery_nibble_pct(right_raw)
        case_pct = _battery_nibble_pct(case_chg & 0x0F)
        chg_nib = (case_chg >> 4) & 0x0F
        if is_single_battery:
            primary_pct = left_pct if left_pct is not None else right_pct
            if primary_pct is not None:
                out["apple_proximity.battery_pct"] = primary_pct
            out["apple_proximity.charging"] = bool(chg_nib & 0x01)
        else:
            if left_pct is not None:
                out["apple_proximity.battery_left_pct"] = left_pct
            if right_pct is not None:
                out["apple_proximity.battery_right_pct"] = right_pct
            if case_pct is not None:
                out["apple_proximity.battery_case_pct"] = case_pct
            out["apple_proximity.charging_case"] = bool(chg_nib & 0x04)
    if not is_single_battery and len(payload) >= 7:
        out["apple_proximity.lid_open_count"] = payload[6]
    return out


@register
def decode_nearby_info(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Continuity Nearby Info (0x10) byte detail.

    Layout (post-length byte):

      payload[0]   status_flags   — high nibble action_code-ish,
                                    low nibble flag bits; exact
                                    semantics shift per iOS release
      payload[1]   class_os_byte  — high nibble = device class
                                    (iPhone / iPad / Mac / ... — matches
                                    ble.py and main.swift),
                                    low nibble = flags / OS hint
      payload[2..] AppleID hash   — partial SHA hint of the AppleID
                                    enabling cross-device coalescing
                                    on Apple's side; no public
                                    semantic, useful as a stable
                                    per-account identifier
    """
    payload = _continuity_payload(d, _TYPE_NEARBY_INFO)
    if payload is None or len(payload) < 2:
        return None
    status = payload[0]
    class_os = payload[1]
    out: dict[str, Any] = {
        "nearby_info.status_hex": f"0x{status:02x}",
        "nearby_info.action_code_hi": (status >> 4) & 0x0F,
        "nearby_info.flags_lo": status & 0x0F,
        "nearby_info.class_byte_hex": f"0x{class_os:02x}",
        "nearby_info.device_class_hi": (class_os >> 4) & 0x0F,
        "nearby_info.flags_or_os_lo": class_os & 0x0F,
    }
    from ..ble import _apple_nearby_info_device_class

    dc = _apple_nearby_info_device_class(class_os)
    if dc:
        out["nearby_info.device_class"] = dc
    if len(payload) > 2:
        out["nearby_info.appleid_hash"] = payload[2:].hex()
    return out


@register
def decode_find_my(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Find My (0x12) short-form target broadcast.

    Layout (post-length byte) for the 2-byte short form most
    devices use:

      payload[0]   status_flags  — community references suggest
                                    bits include "registered to
                                    AppleID" and "lost mode", but
                                    documented mappings disagree
                                    across sources, so we surface
                                    the byte hex without claiming
                                    semantics
      payload[1]   hint_byte     — appears to rotate 0x00–0x03 in
                                    the wild; may be a battery /
                                    rotation-state counter

    The 25-byte long form (AirTag public-key rotation packet) is not
    decoded here — it's an opaque rotating EC public key fragment,
    nothing publicly meaningful to extract.
    """
    payload = _continuity_payload(d, _TYPE_FIND_MY)
    if payload is None or len(payload) < 2:
        return None
    out: dict[str, Any] = {
        "find_my.status_hex": f"0x{payload[0]:02x}",
        "find_my.hint_hex": f"0x{payload[1]:02x}",
    }
    if len(payload) >= 25:
        # Long form — surface the key fragment hex but do not pretend
        # to decode it. Trim to keep modal lines readable.
        out["find_my.key_fragment"] = payload[2:25].hex()
    return out


@register
def decode_handoff(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Continuity Handoff (0x0C) frame detail.

    Layout (post-length byte, length is typically 0x0e = 14 bytes):

      payload[0]   flags             — bit 0 indicates clipboard
                                       contents are present
      payload[1]   seq               — sequence counter increments
                                       per change; lets us tell
                                       "same activity, repeated
                                       advertisement" apart from
                                       "user just shared something"
      payload[2..3]   auth_tag       — GCM tag (truncated)
      payload[4..]    activity_id    — encrypted with the user's
                                       per-Continuity key; opaque
                                       to passive observers
    """
    payload = _continuity_payload(d, _TYPE_HANDOFF)
    if payload is None or len(payload) < 4:
        return None
    flags = payload[0]
    seq = payload[1]
    auth_tag = payload[2:4]
    activity = payload[4:]
    return {
        "handoff.clipboard_present": bool(flags & 0x01),
        "handoff.flags_hex": f"0x{flags:02x}",
        "handoff.seq": seq,
        "handoff.auth_tag": auth_tag.hex(),
        "handoff.activity_id": activity.hex(),
    }


@register
def decode_homekit(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Continuity HomeKit (0x06) accessory advertisement."""
    payload = _continuity_payload(d, _TYPE_HOMEKIT)
    if payload is None or len(payload) < 9:
        return None
    status = payload[0]
    device_id = ":".join(f"{b:02x}" for b in payload[1:7])
    cat_id = int.from_bytes(payload[7:9], "little")
    out: dict[str, Any] = {
        "homekit.status_hex": f"0x{status:02x}",
        "homekit.device_id": device_id,
        "homekit.category_id": cat_id,
    }
    cat_name = _HOMEKIT_CATEGORIES.get(cat_id)
    if cat_name:
        out["homekit.category"] = cat_name
    if len(payload) >= 11:
        out["homekit.global_state"] = int.from_bytes(payload[9:11], "little")
    if len(payload) >= 12:
        out["homekit.config_num"] = payload[11]
    return out


@register
def decode_airplay_target(d: BLEDevice) -> dict[str, Any] | None:
    """Apple Continuity AirPlay Target (0x09) frame detail."""
    payload = _continuity_payload(d, _TYPE_AIRPLAY_TARGET)
    if payload is None or len(payload) < 6:
        return None
    out: dict[str, Any] = {
        "airplay.flags_hex": f"0x{payload[0]:02x}",
        "airplay.config_seed_hex": f"0x{payload[1]:02x}",
        "airplay.ipv4": ".".join(str(b) for b in payload[2:6]),
    }
    return out
