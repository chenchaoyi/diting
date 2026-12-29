"""Canonical Bluetooth SIG 16-bit UUID normalization shared by BLE & decoders."""

from __future__ import annotations

# Standard Bluetooth SIG base UUID tail (24 hex chars, no hyphens):
# 0000XXXX-0000-1000-8000-00805F9B34FB
BLE_BASE_UUID_TAIL = "00001000800000805F9B34FB"


def normalize_ble_uuid16(raw: str) -> str:
    """Collapse a 128-bit Bluetooth SIG base UUID to its uppercase 4-hex short form.

    Accepts hyphenated 36-char, unhyphenated 32-char, or 4-char forms (with
    optional surrounding whitespace). Non-SIG 128-bit UUIDs are returned
    uppercased with hyphens stripped so callers can match vendor UUIDs
    consistently.
    """
    u = raw.strip().upper().replace("-", "")
    if len(u) == 32 and u.startswith("0000") and u.endswith(BLE_BASE_UUID_TAIL):
        return u[4:8]
    return u
