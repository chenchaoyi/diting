"""Async BLE scanning layer.

Spawns the Swift helper's ``ble-scan`` subcommand, reads its JSONL
stdout in the background, and emits :class:`BLEScanUpdate` snapshots
on a fixed cadence. The TUI consumes the snapshots like
:class:`diting.poller.WiFiPoller` consumes Wi-Fi events — different
sources, same async-iterator shape.

The poller is responsible for:

- maintaining a rolling map ``{identifier: BLEDevice}`` of every
  advertisement seen,
- resolving the manufacturer-data company-ID prefix to a vendor name
  via the bundled Bluetooth SIG snapshot,
- expiring entries unseen for more than ``ttl_s`` seconds (default 30,
  reflecting macOS-side ad coalescing — most active devices repeat
  every few seconds),
- folding rotated-UUID duplicates into a single row using a
  fuzzy-merge over (vendor_id, name, recent RSSI window).

Permission failures are surfaced cleanly: the helper exits with code 3
and a JSON ``{"error": "..."}`` line; the poller flips
``permission_state`` to ``"denied"`` and keeps yielding empty
snapshots so the TUI's BLE panel can render its "(BLE permission
required)" placeholder without crashing.

Subprocess crashes (e.g. SIGKILL during a system Bluetooth restart)
are treated similarly: future snapshots are empty; no exception
bubbles up.
"""

from __future__ import annotations

import asyncio
import functools
from collections import deque
import json
import os
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .events import BLEDeviceLeftEvent, BLEDeviceSeenEvent
from .sanitize import put_bounded, sanitize_text


# ---------- public dataclasses ----------

@dataclass(frozen=True, slots=True)
class BLEDevice:
    """One BLE peripheral as currently understood by the poller.

    ``identifier`` is the CoreBluetooth per-host UUID, lower-cased.
    Modern devices rotate this UUID for privacy, so the same physical
    device can appear under multiple identifiers over time. The
    fuzzy merger in :func:`merge_for_display` collapses such cases by
    matching on ``(vendor_id, name)`` plus an RSSI tolerance window;
    when entries fold, ``merged_count`` exceeds 1 and the renderer
    shows a ``(merged N)`` badge.

    Schema-3 (v0.6.0+) optional fields:

    - ``type`` is the helper's public-format detection result —
      ``"iBeacon"``, ``"AirTag"``, ``"Eddystone-URL"``, ``"Tile"``,
      ``"SmartTag"``, ``"Swift Pair"``, etc. None when the device's
      advertisement is not in any well-documented format.
    - ``device_class`` is the Apple Nearby Info device-class nibble
      decoded into ``"iPhone"`` / ``"iPad"`` / ``"Mac"`` / ``"Apple
      TV"`` / ``"HomePod"`` / ``"Apple Watch"``. None for non-Apple
      devices and for Apple devices not advertising Nearby Info.
    - ``is_connected`` is True for entries that came from the helper's
      ``retrieveConnectedPeripherals`` snapshot (your AirPods, Magic
      Keyboard, etc., which are not advertising and so otherwise
      invisible to the BLE panel). Connected entries have no RSSI
      reading and are sorted alphabetically by name in the panel.
    """

    identifier: str
    name: str | None
    vendor: str | None
    vendor_id: int | None
    services: tuple[str, ...]
    rssi_dbm: int | None
    is_connectable: bool
    first_seen: datetime
    last_seen: datetime
    ad_count: int
    merged_count: int = 1
    type: str | None = None
    device_class: str | None = None
    is_connected: bool = False
    # Exponential-moving-average RSSI used as the *sort* key in the
    # panel so a 5–15 dB single-packet jitter (normal for BLE) does
    # not cause neighbouring rows to swap on every snapshot. Display
    # still uses ``rssi_dbm`` because the user wants to see the live
    # value, not a smoothed one. ``None`` until at least one valid
    # RSSI sample arrives; matches ``rssi_dbm`` for the very first
    # sample so the first render is not artificially weighted.
    rssi_smooth: int | None = None
    # Schema-4 (v0.8.0+) raw advertisement-data passthrough. Empty / None
    # for older helpers. Plumbed through so downstream payload decoders
    # (sensor data, Eddystone, MiBeacon, Govee, SwitchBot) can run
    # against the raw bytes without re-implementing a CoreBluetooth
    # bridge in Python.
    #
    # Manufacturer-specific data, hex-encoded. The first 2 bytes are
    # the SIG company ID (little-endian, mirrors ``vendor_id``); the
    # remainder is vendor-specific payload. Helper emits this when the
    # advertisement carries ``CBAdvertisementDataManufacturerDataKey``.
    manufacturer_hex: str | None = None
    # ``service_data`` is a tuple of (uuid_string, hex_bytes) pairs
    # rather than a dict so the dataclass stays frozen + hashable. Keys
    # are CBUUID strings as emitted by the helper (16-bit short like
    # "FEAA" or 128-bit canonical like "FD5A0000-..."); values are the
    # raw payload as hex, matching ``manufacturer_hex``'s encoding.
    service_data: tuple[tuple[str, str], ...] = ()
    # CoreBluetooth's ``CBAdvertisementDataTxPowerLevelKey``: the
    # transmitter's reported tx power in dBm. Consumers can derive a
    # rough distance from ``tx_power_dbm − rssi_dbm``.
    tx_power_dbm: int | None = None
    # ``CBAdvertisementDataSolicitedServiceUUIDsKey`` — services the
    # peripheral wants to be connected for. Useful for HID / Find My
    # peer-discovery rows that omit primary service UUIDs.
    solicited_service_uuids: tuple[str, ...] = ()
    # ``CBAdvertisementDataOverflowServiceUUIDsKey`` — UUIDs that
    # didn't fit in the primary 31-byte adv frame. Apple Continuity
    # secondary advertisements land here.
    overflow_service_uuids: tuple[str, ...] = ()


class BLEHistory:
    """Per-device rolling RSSI sample buffer.

    BLEDevice is a frozen dataclass with one current reading per
    field; tracking history requires a separate, mutable container.
    Each ``identifier`` gets a deque of ``(timestamp, rssi_dbm)``
    pairs capped at ``maxlen`` samples — enough to draw a 30-sample
    sparkline in the detail modal without growing unbounded over a
    multi-hour session.

    Devices that drop out of the snapshot are pruned via
    :meth:`expire` so a long session of churning random-MAC
    advertisers does not leak history forever.
    """

    def __init__(self, *, maxlen: int = 60) -> None:
        from collections import deque
        self._samples: dict[str, "deque[tuple[datetime, int]]"] = {}
        self._maxlen = maxlen
        self._deque = deque  # closed over for ``record``

    def record(
        self, identifier: str, ts: datetime, rssi_dbm: int | None,
    ) -> None:
        """Append one sample to the device's history.

        ``rssi_dbm = None`` is silently dropped — connected
        peripherals from IOBluetoothDevice never get an RSSI
        reading and would otherwise pollute the buffer with
        sentinel values. The cap is enforced by the deque, so old
        samples roll off the front as new ones arrive.
        """
        if rssi_dbm is None:
            return
        buf = self._samples.get(identifier)
        if buf is None:
            buf = self._deque(maxlen=self._maxlen)
            self._samples[identifier] = buf
        elif buf and buf[-1][0] == ts:
            # Skip duplicate stale snapshot timestamps so idle devices do not
            # fill the sparkline with flat synthetic copies every 2 s.
            return
        buf.append((ts, rssi_dbm))

    def get(self, identifier: str) -> list[tuple[datetime, int]]:
        """Return a copy of the history for ``identifier``.

        Empty list if we have nothing — the renderer treats that
        the same as "device just appeared, no signal yet".
        """
        return list(self._samples.get(identifier, ()))

    def expire(self, keep_ids: set[str]) -> None:
        """Drop history for identifiers not in ``keep_ids``.

        Called once per snapshot in the App. Without this a
        scenario where a busy office churns through 200 distinct
        random-MAC iPhones in an hour would accumulate 200
        deques worth of stale history we will never render.
        """
        for ident in list(self._samples.keys()):
            if ident not in keep_ids:
                del self._samples[ident]


# MiBeacon (Xiaomi / Anhui Huami) service-data UUID + the frame-control bit
# that signals the device's real MAC is embedded in the frame. Mi Band /
# Amazfit / Huami wearables advertise here (NOT via manufacturer-data), with a
# rotating BLE address and usually no name — so the embedded MAC is the only
# stable per-device identity they offer.
_MIBEACON_UUID_FRAGMENT = "fe95"
_MIBEACON_MAC_INCLUDED = 0x0010


def service_data_identity(
    service_data: "tuple[tuple[str, str], ...] | None",
) -> str | None:
    """A stable per-device id decoded from a known service-data schema, else
    ``None``.

    Currently parses MiBeacon (service UUID ``FE95``): when the frame-control
    ``MAC included`` bit is set, the six little-endian bytes after the
    product-id + frame-counter header are the device's real MAC — stable across
    BLE-address rotation. Returns a namespaced token (``mibeacon:<mac>``) so
    schemas can't collide. Never raises on malformed / short / wrong-schema
    input — it abstains.
    """
    for entry in service_data or ():
        if not (isinstance(entry, tuple) and len(entry) == 2):
            continue
        uuid, hex_body = entry
        if not isinstance(uuid, str) or _MIBEACON_UUID_FRAGMENT not in uuid.lower():
            continue
        if not isinstance(hex_body, str):
            continue
        try:
            b = bytes.fromhex(hex_body)
        except ValueError:
            continue
        # frame-control (2, LE) + product-id (2) + frame-counter (1) + MAC (6)
        if len(b) < 11:
            continue
        if not (int.from_bytes(b[0:2], "little") & _MIBEACON_MAC_INCLUDED):
            continue
        mac = b[5:11][::-1]  # little-endian on the wire
        return "mibeacon:" + ":".join(f"{x:02x}" for x in mac)
    return None


def is_silent_device(d: BLEDevice) -> bool:
    """True iff the device's broadcast carries zero identifying info.

    A "silent" beacon transmits only RSSI and a connectable flag — no
    manufacturer_id, no service UUIDs, no localName, no Apple Continuity
    type byte, no Nearby-Info device class. There is literally nothing
    in the advertisement payload that any decoder can resolve, so the
    UI distinguishes ``(anonymous)`` (truly silent) from ``(unknown)``
    (vendor lookup chain failed but at least something was broadcast).
    """
    return (
        d.vendor is None
        and d.vendor_id is None
        and not d.services
        and not d.service_data
        and not d.solicited_service_uuids
        and not d.overflow_service_uuids
        and not d.name
        and not d.type
        and not d.device_class
    )


@dataclass(frozen=True, slots=True)
class BLEScanUpdate:
    """One pass of currently-visible BLE devices.

    ``permission_state`` summarises the helper's reachability:

    - ``"granted"``  — at least one ad parsed successfully
    - ``"denied"``   — helper reported ``"bluetooth unauthorized"`` or
      exited with code 3
    - ``"unavailable"`` — the helper binary could not be spawned
    - ``"unknown"``  — initial state before the first event

    ``devices`` is the advertising list, post-merge, sorted by RSSI
    desc. ``connected`` is a parallel list of currently-connected
    peripherals (AirPods you're listening to, Magic Keyboard you're
    typing on) that the OS knows about but that are not advertising.
    Connected entries skip the fuzzy-merger (no RSSI, no UUID rotation).
    """

    devices: list[BLEDevice]
    permission_state: str
    connected: list[BLEDevice] = field(default_factory=list)


# ---------- vendor lookup ----------

_VENDORS_PATH = Path(__file__).resolve().parent / "data" / "bluetooth_vendors.json"
_VENDORS_DEFAULT_CACHE: dict[int, str] | None = None


def load_vendors(path: Path | None = None) -> dict[int, str]:
    """Load the bundled Bluetooth-SIG company-ID → vendor-name map.

    The file ships in ``src/diting/data/bluetooth_vendors.json`` and
    is regenerated by ``make update-vendors``. ``_meta`` is filtered
    out. A missing or unreadable file yields an empty dict — vendor
    resolution then falls through to ``None`` and the UI shows the
    raw company ID.
    """
    global _VENDORS_DEFAULT_CACHE
    is_default = path is None or path == _VENDORS_PATH
    if is_default and _VENDORS_DEFAULT_CACHE is not None:
        return _VENDORS_DEFAULT_CACHE
    target = _VENDORS_PATH if path is None else path
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[int, str] = {}
    for k, v in data.items():
        if k == "_meta":
            continue
        try:
            out[int(k)] = str(v)
        except (TypeError, ValueError):
            continue
    if is_default:
        _VENDORS_DEFAULT_CACHE = out
    return out


def lookup_vendor(company_id: int | None, vendors: dict[int, str]) -> str | None:
    """Resolve a Bluetooth SIG company ID to a vendor name, or None.

    Company ID ``0x0000`` is historically assigned to Ericsson Technology
    Licensing, but cheap printers, displays, and IoT firmware routinely leave
    the 2-byte prefix zero-filled. Skip ``0`` so those devices fall through to
    service-UUID or name-pattern resolution instead of misreporting Ericsson.
    """
    if company_id is None or company_id == 0:
        return None
    return vendors.get(company_id)


# ---------- IEEE OUI lookup (canonical implementation in diting.oui) ----------
#
# Re-exported here so existing callers and tests importing OUI helpers from
# `diting.ble` keep working without modification.
from .oui import (  # noqa: E402, F401
    _OUIS_MA_M_PATH,
    _OUIS_MA_S_PATH,
    _OUIS_PATH,
    _load_oui_cached,
    _split_mac_octets,
    load_ouis,
    load_ouis_layered,
    lookup_oui_vendor,
)


# ---------- service category inference ----------

# 16-bit Bluetooth SIG GATT service UUIDs the user is likely to recognise.
# These hand-curated names take priority over the upstream SIG names —
# the SIG label for 0x1812 is "Human Interface Device" but every keyboard
# user we have ever met calls it "HID". Anything missed here falls
# through to the bundled SIG GATT-services map, then to the bundled
# member-UUID map, then to the raw UUID. The names route through
# i18n.t() at the call site so the Chinese UI translates them.
_SERVICE_CATEGORY: dict[str, str] = {
    "180D": "Heart Rate",
    "1812": "HID",
    "1124": "HID Keyboard",
    "1108": "Audio",
    "110A": "Audio",
    "110B": "Audio",
    "110C": "Audio",
    "110D": "Audio",
    "110E": "Audio",
    "110F": "Audio",
    "111E": "Audio",
    "FE9F": "Google Nearby",
    "FD5A": "Find My",
    "FD44": "Find My",
}

from ._ble_uuid import normalize_ble_uuid16 as _normalize_uuid


# ---------- bundled SIG UUID tables (GATT services + member UUIDs) ----------

_GATT_SERVICES_PATH = (
    Path(__file__).resolve().parent / "data" / "bluetooth_gatt_services.json"
)
_MEMBER_UUIDS_PATH = (
    Path(__file__).resolve().parent / "data" / "bluetooth_member_uuids.json"
)
_APPEARANCES_PATH = (
    Path(__file__).resolve().parent / "data" / "bluetooth_appearances.json"
)


@functools.lru_cache(maxsize=16)
def _load_uuid_table_cached(
    resolved_path: str, mtime_ns: int, size: int,
) -> dict[str, str]:
    del mtime_ns, size  # cache invalidation keys only
    try:
        data = json.loads(Path(resolved_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        str(k).upper(): str(v)
        for k, v in data.items()
        if k != "_meta" and isinstance(v, str)
    }


def _load_uuid_table(path: Path) -> dict[str, str]:
    """Load a 4-char hex-keyed JSON table; ``_meta`` filtered out.
    Cached in-process by ``(resolved_path, mtime_ns, size)``."""
    try:
        st = path.stat()
    except OSError:
        return {}
    if not path.is_file():
        return {}
    return _load_uuid_table_cached(
        str(path.resolve()), st.st_mtime_ns, st.st_size,
    )


def load_gatt_services(path: Path | None = None) -> dict[str, str]:
    """Load the bundled SIG 16-bit GATT service UUID → name map.

    Source: ``assigned_numbers/uuids/service_uuids.yaml``. Regenerate
    with ``make update-vendors``. A missing file is tolerated and
    yields an empty dict; UUIDs then fall through to the raw value.
    """
    return _load_uuid_table(path or _GATT_SERVICES_PATH)


def load_member_uuids(path: Path | None = None) -> dict[str, str]:
    """Load the bundled SIG 16-bit member-assigned UUID → company map.

    Source: ``assigned_numbers/uuids/member_uuids.yaml``. Each entry
    is a UUID the SIG handed out to one company (e.g. FDAA → Xiaomi).
    Used both for the service column ("Xiaomi service") and as a
    vendor fallback when the device's advertisement omits the
    manufacturer-data company-ID.
    """
    return _load_uuid_table(path or _MEMBER_UUIDS_PATH)


_APPEARANCES_DEFAULT_CACHE: dict[int, str] | None = None


def load_appearances(path: Path | None = None) -> dict[int, str]:
    """Load the bundled SIG 16-bit GATT Appearance → category/subcategory map.

    Source: ``assigned_numbers/core/appearance_values.yaml``. Maps decimal
    16-bit appearance codes (e.g. 961 → "Keyboard", 962 → "Mouse").
    """
    global _APPEARANCES_DEFAULT_CACHE
    is_default = path is None or path == _APPEARANCES_PATH
    if is_default and _APPEARANCES_DEFAULT_CACHE is not None:
        return _APPEARANCES_DEFAULT_CACHE
    target = path or _APPEARANCES_PATH
    raw = _load_uuid_table(target)
    out: dict[int, str] = {}
    for k, v in raw.items():
        try:
            out[int(k)] = v
        except ValueError:
            continue
    if is_default:
        _APPEARANCES_DEFAULT_CACHE = out
    return out


# Name-pattern → vendor inference. Last-resort fallback for the
# real-world cases where a device broadcasts a recognisable brand
# string in its localName field but either (a) carries no
# manufacturer-data company-id, (b) uses a private / unassigned
# cid the SIG hasn't published, or (c) only carries vendor-private
# 128-bit service UUIDs we cannot map. Examples observed in real
# Mac scans: a Jabra Elite 8 Active broadcasting cid 14666 (not
# in SIG's public list); a Mi Smart Band 6 broadcasting only a
# private 128-bit service UUID; a MOMAX charger broadcasting only
# its localName. Patterns are anchored at the start of the name
# (^) for high-precision brand identification — substring match
# would over-claim ("Apple-Pie-Recipe" should not vendor-resolve
# to Apple).
_NAME_PATTERN_VENDORS: tuple[tuple[str, str], ...] = (
    # Audio
    (r"^LE-Jabra\b", "Jabra (GN Audio)"),
    (r"^Jabra\b", "Jabra (GN Audio)"),
    (r"^Galaxy Buds\b", "Samsung"),
    (r"^Galaxy Watch\b", "Samsung"),
    (r"^Galaxy ", "Samsung"),
    (r"^WH-\d", "Sony"),                 # Sony WH-1000XM, etc
    (r"^WF-\d", "Sony"),                 # Sony WF earbuds
    (r"^LE_WH-\d", "Sony"),              # LE-prefixed variant
    (r"^Bose\b", "Bose"),
    (r"^Beats\b", "Apple (Beats)"),
    (r"^Sennheiser\b|^MOMENTUM\b", "Sennheiser"),
    (r"^JBL\b", "JBL (Harman)"),
    (r"^UGREEN\b", "UGREEN"),
    (r"^Anker\b", "Anker"),
    (r"^Soundcore\b", "Anker (Soundcore)"),
    # Wearables / fitness
    (r"^Mi (Smart )?Band\b", "Xiaomi"),
    (r"^Xiaomi Smart Band\b", "Xiaomi"),
    (r"^Xiaomi (Buds|Watch|Pad)\b", "Xiaomi"),
    (r"^Mi Watch\b", "Xiaomi"),
    (r"^Redmi (Watch|Buds|Note|K\d)\b", "Xiaomi (Redmi)"),
    (r"^POCO\b", "Xiaomi (POCO)"),
    (r"^Polar\b", "Polar Electro Oy"),
    (r"^H10\b", "Polar Electro Oy"),
    (r"^Fitbit\b", "Google (Fitbit)"),
    (r"^(Charge|Inspire|Sense|Luxe|Versa)\b", "Google (Fitbit)"),
    (r"^Garmin\b", "Garmin"),
    (r"^OURA\b", "Oura"),
    (r"^(Forerunner|Venu|Fenix|Epix|Instinct)\b", "Garmin"),
    # Phones / tablets / Macs that surface a useful name (anchored prefix or
    # trailing model word so "AAAAiPhone" / "ccy MBP2024 M4 Office" match
    # without firing on arbitrary prose like "My iPhone is great").
    (r"^iPhone\b|iPhone$", "Apple, Inc."),
    (r"^iPad\b|iPad$", "Apple, Inc."),
    (r"\bMacBook\b|\bMBP\d*\b|的Mac\b|\biMac\b", "Apple, Inc."),
    (r"^Mac mini\b", "Apple, Inc."),
    # Apple peripherals — patterns are NOT anchored, so user-renamed
    # variants like "ccy's Magic Keyboard" still match. The tokens
    # are distinctive enough that false positives are unlikely.
    (r"\bMagic Keyboard\b", "Apple, Inc."),
    (r"\bMagic Mouse\b", "Apple, Inc."),
    (r"\bMagic Trackpad\b|\bTrackpad\b", "Apple, Inc."),
    (r"\bAirPods\b", "Apple, Inc."),
    (r"\bApple Watch\b", "Apple, Inc."),
    (r"\bApple TV\b", "Apple, Inc."),
    (r"\bAirPort\b", "Apple, Inc."),
    (r"\bHomePod\b", "Apple, Inc."),
    (r"\bApple Pencil\b", "Apple, Inc."),
    (r"^HUAWEI\b|^FreeBuds\b", "Huawei"),
    (r"^Honor\b", "Honor"),
    (r"^OPPO\b", "OPPO"),
    (r"^OnePlus\b", "OnePlus"),
    (r"^vivo\b", "vivo"),
    (r"^realme\b", "realme"),
    # Gaming / peripherals
    (r"^Xbox\b", "Microsoft"),
    (r"^DualSense\b", "Sony"),
    (r"^Razer\b", "Razer"),
    # Charging accessories
    (r"^MOMAX\b", "MOMAX"),
    (r"^Belkin\b", "Belkin"),
    # Printers
    (r"^HP-\w", "HP"),
    (r"^Printer[_\d]", "Printer"),
    (r"^Brother\b", "Brother"),
    (r"^Canon\b", "Canon"),
    (r"^EPSON\b", "EPSON"),
    # Misc smart-home / IoT brands
    (r"^Tile\b", "Tile, Inc."),
    (r"^Chipolo\b", "Chipolo"),
    (r"^Yeelight\b", "Xiaomi (Yeelight)"),
    (r"^Aqara\b", "Aqara (Lumi)"),
    (r"^Mijia\b", "Xiaomi (Mijia)"),
    (r"^SwitchBot\b", "SwitchBot (Woan)"),
    (r"^WoHand\b", "SwitchBot (Woan)"),
    (r"^WoSensorTH\b", "SwitchBot (Woan)"),
    (r"^Govee\b", "Govee"),
    (r"^GVH\d", "Govee"),
    (r"^Qingping\b", "Qingping"),
    (r"^LYWSD", "Xiaomi (Mijia)"),
    (r"^CGD[1K]|^CGG[13]", "Qingping"),
    (r"^Nothing\b", "Nothing"),
    (r"^Marshall\b", "Marshall"),
    (r"^Shokz\b|^OpenRun\b|^OpenFit\b", "Shokz"),
    (r"^sanag\b", "Sanag"),
    (r"^Beoplay\b|^Beosound\b", "Bang & Olufsen"),
    (r"^Sonos\b", "Sonos"),
    (r"^Dyson\b", "Dyson"),
    (r"^DJI[- ]", "DJI"),
    (r"^Logi\b|^MX (Master|Keys|Anywhere|Vertical|Ergo)\b", "Logitech"),
    (r"^Keychron\b", "Keychron"),
    (r"^NuPhy\b", "NuPhy"),
    (r"^HHKB\b", "PFU (HHKB)"),
    (r"^Hue\b", "Philips Hue"),
    (r"^Roborock\b", "Roborock"),
    (r"^Dreame\b", "Dreame"),
    (r"^EcoFlow\b", "EcoFlow"),
    (r"^Amazfit\b", "Anhui Huami (Amazfit)"),
    (r"^Zepp\b", "Anhui Huami (Zepp)"),
    (r"^BTHome\b", "BTHome"),
    (r"^Shelly\b", "Shelly"),
    (r"^BOE_", "BOE"),
    (r"^Bowie\b", "Baseus"),
    (r"^EDIFIER\b", "Edifier"),
    (r"^S[0-9a-f]{16}[CR]$", "Tesla"),
    (r"^SIBYL\b", "SIBYL"),
    (r"^WUQI", "Wuqi"),
)


_NAME_DEVICE_CLASSES: tuple[tuple[str, str], ...] = (
    (r"\bMagic Keyboard\b|\bKeyboard\b|^Keychron\b|^NuPhy\b|^HHKB\b|^MX Keys\b", "Keyboard"),
    (r"\bTrackpad\b", "Trackpad"),
    (r"\bMagic Mouse\b|^MX (?:Master|Anywhere|Vertical|Ergo)\b|\bMouse\b", "Mouse"),
    (r"\bApple Pencil\b", "Peripheral"),
    (r"^Xbox\b|\bDualSense\b", "Gaming"),
    (r"\b(?:HUAWEI|HONOR|Mi(?: Smart)?|Xiaomi Smart)\s+Band\b", "Fitness Band"),
    (r"\b(?:HUAWEI|HONOR|Xiaomi(?: Smart)?|Mi)\s+Watch\b", "Wearable"),
    (r"\bMacBook\b|\bMBP\d*\b|的Mac\b|\biMac\b|\bMac (?:mini|Studio|Pro)\b", "Mac"),
    (r"^Bowie\b|^EDIFIER\b|\bBuds\b|\bAirPods\b|\bFreeBuds\b|\bEarbuds\b", "Audio"),
    (r"^Printer[_\d]", "Printer"),
)


def _infer_device_class_from_name(name: str | None) -> str | None:
    if not name:
        return None
    for pattern, cls in _NAME_DEVICE_CLASSES:
        if re.search(pattern, name, re.IGNORECASE):
            return cls
    return None


_EPHEMERAL_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/=_-]{12,32}$")


_VENDOR_SERIAL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,15}_[0-9a-fA-F]{4,16}$")


def is_ephemeral_token_name(name: str | None) -> bool:
    """True when ``name`` looks like an ephemeral Base64/random app beacon token
    (e.g. ``HAA2u1r+A+D/``, ``NGNSCTGi1VWQot0QpKQUXGV20``) broadcast by
    attendance/chat SDKs rather than a human-readable device name."""
    if not name:
        return False
    s = name.strip()
    if not _EPHEMERAL_TOKEN_RE.match(s):
        return False
    if _VENDOR_SERIAL_RE.match(s) or len(s.split("_")) >= 3:
        return False
    if lookup_name_vendor(s) is not None:
        return False
    has_upper = any("A" <= c <= "Z" for c in s)
    has_lower = any("a" <= c <= "z" for c in s)
    has_digit = any("0" <= c <= "9" for c in s)
    if not (has_upper and has_lower):
        return False
    if not has_digit:
        # Purely alphabetic 20–32 char rotating Base64 tokens (e.g.
        # "NGMeaxtVLKxpmRUpUWHEVroTw") occasionally contain zero digits, but
        # exhibit frequent upper<->lower case transitions (>= 6 switches),
        # whereas normal CamelCase names like "ConferenceRoomSpeaker" have few.
        if len(s) >= 20 and s.isalpha():
            transitions = sum(
                1
                for a, b in zip(s, s[1:])
                if ("A" <= a <= "Z") != ("A" <= b <= "Z")
            )
            return transitions >= 6
        return False
    # Short (12–15 char) tokens require Base64 punctuation (+, /, =) so normal
    # CamelCase product names like "KeychronK3Pro" are never misclassified.
    if len(s) < 16 and not any(c in "+/=" for c in s):
        return False
    return True


_COMPILED_NAME_PATTERN_VENDORS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), vendor)
    for pattern, vendor in _NAME_PATTERN_VENDORS
    if vendor is not None
)


def lookup_name_vendor(name: str | None) -> str | None:
    """Heuristic vendor inference from a localName prefix.

    Last-resort path when manufacturer-data and member-UUID lookups
    have both abstained. Pattern-matching is fragile by definition
    — a renamed AirPods called ``"Mi Earbuds"`` would falsely
    resolve to Xiaomi — but in practice the patterns hit
    high-confidence brand-prefix conventions every audio /
    wearable / charging accessory follows. Returns None when no
    pattern fires.
    """
    if not name:
        return None
    for regex, vendor in _COMPILED_NAME_PATTERN_VENDORS:
        # Use search rather than match so patterns without a leading
        # ``^`` anchor can fire on substrings — `Magic Keyboard` shows
        # up in user-renamed peripherals like "ccy's Magic Keyboard"
        # which a strict prefix match would miss. Patterns that DO want
        # to anchor at the start keep their explicit ``^``.
        if regex.search(name):
            return vendor
    return None


# Curated 128-bit member UUIDs that SIG has assigned to vendors but
# that we cannot collapse to a 4-char short form via _normalize_uuid
# (their tail is not the BLE base UUID). Without this table, Mi Band /
# Huami devices broadcasting `5A310100-0000-0000-0000-000000000000`
# would land in the (unknown) bucket because the bundled member-UUID
# JSON only carries 16-bit short keys.
_LONG_MEMBER_UUIDS: dict[str, str] = {
    # Anhui Huami — Mi Band 3+, Amazfit, Zepp
    "5A310100000000000000000000000000": "Anhui Huami Information Technology Co., Ltd.",
    "5A310200000000000000000000000000": "Anhui Huami Information Technology Co., Ltd.",
    "5A310300000000000000000000000000": "Anhui Huami Information Technology Co., Ltd.",
    # SwitchBot / Woan Technology
    "CBA20D00224D11E69FB80002A5D5C51B": "Woan Technology (SwitchBot)",
    # Nordic Semiconductor UART Service (widely used by ESP32 / maker / IoT)
    "6E400001B5A3F393E0A9E50E24DCCA9E": "Nordic Semiconductor ASA",
    # Tesla Vehicle Key BLE service
    "00000211B2D143F09B88960CEBF8B91E": "Tesla, Inc.",
    # Oura Ring
    "98ED0001A54111E4B6A00002A5D5C51B": "Oura Health Oy",
    # Philips Hue
    "932C32BD000047A2835AA8D455B859DD": "Signify (Philips Hue)",
    # Logitech Bolt / Logi Options+
    "00010000000010008000011F2000046D": "Logitech International SA",
    # Sony Audio Control
    "96CC203E506846AD9F56F11C86A42E4C": "Sony Corporation",
    # Espressif BluFi / Provisioning
    "021A900403824AEAFFF06625E5E20000": "Espressif Inc.",
    # Fitbit
    "ADABFB006E7D4601BDA2BFFAA68956BA": "Google (Fitbit)",
    # Nordic Semiconductor DFU
    "8EC90001F3154F609FB8838830DAEA50": "Nordic Semiconductor ASA",
}


# Cross-vendor protocol UUIDs: advertising these identifies the *protocol*
# (Google Fast Pair, Matter, BTHome, Eddystone, Exposure Notification), NOT
# the hardware manufacturer. Skip them in `lookup_member_vendor` so third-party
# earbuds supporting Fast Pair (`FE2C`) are not mislabelled "Google LLC".
_PROTOCOL_MEMBER_UUIDS = frozenset({
    "FE2C",  # Google Fast Pair
    "FEAA",  # Eddystone
    "FD6F",  # Exposure Notification
    "FFF6",  # Matter
    "FCD2",  # BTHome
})

# Brand-specific SIG member UUIDs that reliably override non-SIG manufacturer
# payload headers colliding with unrelated SIG company IDs (e.g. Bose
# headphones advertise proprietary prefix 0x01 0x09 = CID 0x0901 "Lucimed"
# alongside Bose's own SIG member UUIDs FEBE / FDD2).
_BRAND_PRIORITY_SERVICE_UUIDS: dict[str, str] = {
    "FEBE": "Bose Corporation",
    "FDD2": "Bose Corporation",
}


def _is_sig_16bit_uuid(short: str) -> bool:
    """True when a 4-hex-char 16-bit UUID falls in Bluetooth SIG allocated ranges
    (0x1800–0x2BFF services/characteristics/units or 0xFC00–0xFFFF member/SDO)."""
    if len(short) != 4:
        return True
    try:
        val = int(short, 16)
    except ValueError:
        return True
    return (0x1800 <= val <= 0x2BFF) or (0xFC00 <= val <= 0xFFFF)


def has_non_sig_payload_uuids(services: tuple[str, ...] | list[str]) -> bool:
    """True when ``services`` carries >=2 non-SIG 16-bit UUIDs (outside
    0x1800–0x2BFF and 0xFC00–0xFFFF) — the CoreBluetooth fingerprint of a
    macOS/iOS app smuggling payload bytes via fake 16-bit service UUIDs."""
    non_sig = 0
    for s in services:
        if not isinstance(s, str):
            continue
        short = _normalize_uuid(s)
        if len(short) == 4 and not _is_sig_16bit_uuid(short):
            non_sig += 1
            if non_sig >= 2:
                return True
    return False


def lookup_member_vendor(
    services: tuple[str, ...] | list[str],
    member_uuids: dict[str, str],
) -> str | None:
    """Resolve a vendor name from the first member UUID in ``services``.

    Used as a fallback when ``manufacturer_id`` is absent. Returns the
    SIG-listed company name verbatim ("Xiaomi Inc.", "Sony Mobile
    Communications") so it sits next to manufacturer-derived vendors
    in the UI without flicker. Cross-vendor protocol UUIDs (Fast Pair,
    Matter, BTHome, Eddystone, Exposure Notification) and CoreBluetooth
    app-layer payload-smuggling frames (multiple non-SIG 16-bit UUIDs)
    are skipped so host Macs/iPhones are not misattributed to an app SDK.
    """
    if has_non_sig_payload_uuids(services):
        return None
    for s in services:
        if not isinstance(s, str):
            continue
        short = _normalize_uuid(s)
        if short in _PROTOCOL_MEMBER_UUIDS:
            continue
        # 16-bit shortform first (covers the bulk of SIG assignments)
        if member_uuids:
            name = member_uuids.get(short)
            if name:
                return name
        # 128-bit fallback: curated vendor UUIDs not in the 16-bit SIG table.
        name = _LONG_MEMBER_UUIDS.get(short)
        if name:
            return name
    return None


# Protocol-utility GATT services advertised by virtually every BLE
# peripheral with bonding. They are legitimate per-row "Services"
# labels but pollute the aggregate Categories diagnostic — see
# bluetooth-scanning spec § "Categories diagnostic SHALL exclude
# protocol-utility GATT services" (caught by the 2026-05-11 audit
# run when "Device Information 20" led the office BLE Categories row).
_PROTOCOL_UTILITY_SERVICES = frozenset({
    "1800",  # Generic Access
    "1801",  # Generic Attribute
    "180A",  # Device Information
})


def _ble_service_categories(dev: "BLEDevice") -> tuple[str, ...]:
    """Resolve a BLEDevice's service UUIDs to friendly category labels.

    Used by the transition-event emitters so a `BLEDeviceSeenEvent`
    can carry `service_categories=("HID",)` or `("HID", "Battery")`.
    Filters out protocol-utility services (Generic Access etc.) the
    way the BLE diagnostics row does. Returns an empty tuple when
    the device advertises no resolvable services.
    """
    cats: list[str] = []
    for svc_uuid in dev.services:
        cat = service_category(svc_uuid, category_only=True)
        if cat and cat not in cats:
            cats.append(cat)
    return tuple(cats)


def service_category(
    uuid: str,
    *,
    gatt: dict[str, str] | None = None,
    member: dict[str, str] | None = None,
    category_only: bool = False,
) -> str | None:
    """Map a service UUID to a user-readable category, or pass through.

    Resolution order:
      1. Hand-curated ``_SERVICE_CATEGORY`` (project-specific friendly
         names like "HID" instead of "Human Interface Device").
      2. ``gatt`` (full SIG 16-bit GATT services list — Battery,
         Device Information, Environmental Sensing, etc.). When
         ``category_only`` is True, the three protocol-utility
         services in ``_PROTOCOL_UTILITY_SERVICES`` (Generic Access,
         Generic Attribute, Device Information) are filtered out —
         they aren't device kinds, so the Categories breakdown
         shouldn't count them.
      3. ``member`` (SIG-assigned member UUIDs — FDAA → Xiaomi,
         FD2A → Sony Corporation, etc.). Skipped when
         ``category_only`` is True; the member layer surfaces a
         vendor (company) name, not a service-class label, so
         callers building a "what kind of devices are around" list
         (the BLE diagnostics Categories row) should not consult
         it. Callers labelling the per-row services column DO want
         it as a last-resort vendor hint.
      4. Raw UUID as last resort, or ``None`` when ``category_only``
         is True and nothing in layers 1–2 matched.

    ``gatt`` and ``member`` default to the bundled tables when
    omitted; tests can pass empty dicts to verify the hand-curated
    layer in isolation.
    """
    short = _normalize_uuid(uuid)
    hit = _SERVICE_CATEGORY.get(short)
    if hit is not None:
        return hit
    if gatt is None:
        gatt = load_gatt_services()
    hit = gatt.get(short)
    if hit is not None:
        if category_only and short in _PROTOCOL_UTILITY_SERVICES:
            return None
        return hit
    if category_only:
        # Strict mode for the Categories breakdown: vendor names
        # from the member-UUID layer would dilute the count,
        # which is meant to read as device-class buckets only.
        return None
    if member is None:
        member = load_member_uuids()
    hit = member.get(short)
    if hit is not None:
        return hit
    hit = _LONG_MEMBER_UUIDS.get(short)
    if hit is not None:
        return hit
    return short


# ---------- public-format detection ----------

# Bluetooth SIG company IDs we branch on for deep identification.
_COMPANY_APPLE = 0x004C
_COMPANY_MICROSOFT = 0x0006
_COMPANY_SAMSUNG = 0x0075


def _normalize_service_uuids(obj: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    raw = obj.get("service_uuids") or []
    if isinstance(raw, list):
        for s in raw:
            if isinstance(s, str):
                out.add(_normalize_uuid(s))
    raw_sd = obj.get("service_data")
    if isinstance(raw_sd, dict):
        for k in raw_sd:
            if isinstance(k, str):
                out.add(_normalize_uuid(k))
    return out


def _apple_nearby_info_device_class(action_byte: int) -> str | None:
    """Map the high nibble of the Apple Nearby Info action byte to a
    device class name. Lower-nibble bits are activity / status flags
    we ignore. Mapping comes from the public ``furiousMAC/continuity``
    reference; per-model precision is impossible from this byte alone.
    """
    nibble = (action_byte >> 4) & 0x0F
    return {
        0x1: "iPhone",
        0x2: "iPad",
        0x4: "Mac",
        0x6: "Apple TV",
        0x7: "HomePod",
        0x8: "Vision Pro",
        0x9: "Apple Watch",
    }.get(nibble)


_APPLE_CONTINUITY_TYPE: dict[int, str] = {
    0x05: "AirDrop",
    0x06: "HomeKit",
    0x07: "AirPods",
    0x08: "Hey Siri",
    0x09: "AirPlay target",
    0x0A: "AirPlay source",
    0x0B: "Watch pairing",
    0x0C: "Handoff",
    0x0D: "Tethering target",
    0x0E: "Tethering source",
    0x0F: "Nearby Action",
    0x16: "Apple Proximity",
    0x1C: "Apple Continuity",
}


# Microsoft Cross Device Platform (CDP) protocol type byte. Public
# Microsoft docs and the broadcast-protocol reverse-engineering
# community describe at least these two types. We previously only
# decoded 0x03 (Swift Pair); 0x01 is the general device-discovery
# beacon used by Phone Link / Nearby Sharing — common in any
# office with Windows laptops nearby and significant in real-Mac
# captures (every Surface/Windows machine in earshot).
_MS_CDP_TYPE: dict[int, str] = {
    0x01: "MS device beacon",
    0x03: "Swift Pair",
    0x05: "Swift Pair",
    0x06: "Swift Pair",
    0x08: "Swift Pair",
}


_EDDYSTONE_FRAME_TYPE: dict[int, str] = {
    0x00: "Eddystone-UID",
    0x10: "Eddystone-URL",
    0x20: "Eddystone-TLM",
    0x30: "Eddystone-EID",
    0x40: "Google Find My tracker",
    0x41: "Google Find My tracker",
}


def _eddystone_subtype(obj: dict[str, Any]) -> str:
    """Resolve Eddystone frame subtype from raw ``service_data`` when present."""
    raw_sd = obj.get("service_data")
    if not isinstance(raw_sd, dict):
        return "Eddystone"
    for key, hex_val in raw_sd.items():
        if not isinstance(key, str) or not isinstance(hex_val, str):
            continue
        norm = _normalize_uuid(key)
        if norm != "FEAA" or len(hex_val) < 2:
            continue
        try:
            frame_byte = int(hex_val[:2], 16)
        except ValueError:
            continue
        return _EDDYSTONE_FRAME_TYPE.get(frame_byte, "Eddystone")
    return "Eddystone"


def detect_advertisement(obj: dict[str, Any]) -> tuple[str | None, str | None]:
    """Classify an advertisement payload into (type, device_class).

    Canonical classifier for raw Schema-4 CoreBluetooth payloads emitted
    by ``diting-tianer ble-scan`` (and mirrored to ``diting-mobile`` via
    ``fixtures/ble-decoder-fixtures.json``). Also used as the fallback
    when older helper bundles omit ``type`` / ``device_class``.

    The detector is deliberately conservative — it only labels devices
    whose formats are publicly documented (Tier 1 in the spec). Anything
    outside those returns ``(None, None)``; the panel falls back to
    vendor + service-category for those rows.
    """
    services = _normalize_service_uuids(obj)
    company_id = obj.get("manufacturer_id")
    if isinstance(company_id, bool) or not isinstance(company_id, int):
        company_id = None

    mfg_hex = obj.get("manufacturer_hex")
    mfg_bytes: bytes | None = None
    if isinstance(mfg_hex, str):
        try:
            mfg_bytes = bytes.fromhex(mfg_hex)
        except ValueError:
            mfg_bytes = None

    # 1. Manufacturer-data branches first — disambiguates FD5A (Apple
    #    Find My vs Samsung SmartTag) before service-UUID rules fire.
    if mfg_bytes is not None and company_id is not None:
        if company_id == _COMPANY_APPLE and len(mfg_bytes) >= 3:
            # Walk ALL Continuity (subtype, length, payload) TLVs so a
            # compound frame (e.g. 0x12 Find My + 0x07 Proximity Pairing on
            # AirPods Pro, or 0x0C Handoff + 0x10 Nearby Info on iPhone) picks
            # the most specific type AND still surfaces device_class.
            from .decoders.apple_continuity import (
                apple_proximity_model_from_bytes,
            )

            subtypes: list[tuple[int, int, int]] = []
            pos = 2
            while pos + 1 < len(mfg_bytes):
                st = mfg_bytes[pos]
                ln = mfg_bytes[pos + 1]
                start = pos + 2
                end = start + ln
                if end > len(mfg_bytes):
                    # Truncated single-TLV frame (common in synthetic fixtures):
                    # still inspect the leading subtype byte.
                    if not subtypes:
                        subtypes.append((st, start, len(mfg_bytes)))
                    break
                subtypes.append((st, start, end))
                pos = end
            if not subtypes:
                subtypes.append((mfg_bytes[2], 4, len(mfg_bytes)))

            found_dc: str | None = None
            primary_type: str | None = None
            fallback_find_my: str | None = None
            has_name = isinstance(obj.get("name"), str) and bool(obj.get("name"))

            for st, start, end in subtypes:
                if st == 0x10 and end - start >= 2:
                    dc = _apple_nearby_info_device_class(mfg_bytes[start + 1])
                    if dc is not None and found_dc is None:
                        found_dc = dc
                elif st == 0x02 and primary_type is None:
                    primary_type = "iBeacon"
                elif st == 0x07:
                    model = apple_proximity_model_from_bytes(mfg_bytes)
                    primary_type = model or "AirPods"
                elif st == 0x12:
                    # Apple Find My 0x12 status byte (first byte of TLV value):
                    # bits 4..5 identify device kind: 0=offline Apple device,
                    # 1=AirTag, 2=3rd-party Find My accessory, 3=AirPods.
                    device_kind = (
                        (mfg_bytes[start] >> 4) & 0x03
                        if start < len(mfg_bytes)
                        else 0
                    )
                    if device_kind == 3:
                        if primary_type is None:
                            primary_type = "AirPods"
                        if found_dc is None:
                            found_dc = "Audio"
                    else:
                        is_airtag = (end - start) >= 21 and not has_name
                        fallback_find_my = "AirTag" if is_airtag else "Find My target"
                else:
                    label = _APPLE_CONTINUITY_TYPE.get(st)
                    if label is not None and primary_type is None:
                        primary_type = label

            best_type = primary_type or fallback_find_my
            if best_type is not None or found_dc is not None:
                return best_type, found_dc
        if company_id == _COMPANY_MICROSOFT and len(mfg_bytes) >= 3:
            label = _MS_CDP_TYPE.get(mfg_bytes[2])
            if label is not None:
                return label, None
        if company_id == _COMPANY_SAMSUNG and "FD5A" in services:
            return "SmartTag", None
        if company_id == _COMPANY_SAMSUNG and len(mfg_bytes) >= 3 and mfg_bytes[2] == 0x42:
            return "Samsung Continuity", None
        if company_id == 0x011B:  # Hewlett Packard Enterprise (Aruba)
            if len(mfg_bytes) >= 3 and mfg_bytes[2] == 0x08:
                return "Aruba AP beacon", "Access Point"
            return "Aruba beacon", "Access Point"
        if company_id == 0x0087:  # Garmin International, Inc.
            return "Garmin wearable", "Wearable"
        if company_id == 0x0157:  # Anhui Huami Information Technology Co., Ltd.
            return "Amazfit / Zepp", "Wearable"
        if company_id == 0x012D:  # Sony Corporation
            return "Sony audio", "Audio"
        if company_id == 0x009E:  # Bose Corporation
            return "Bose audio", "Audio"
        if company_id == 0x0057:  # Harman International (JBL / Harman Kardon)
            return "JBL audio", "Audio"
        if company_id == 0x0067:  # GN Audio (Jabra)
            return "Jabra audio", "Audio"
        if company_id in (0x0494, 0x0BA3):  # Sennheiser / Sonova
            return "Sennheiser audio", "Audio"
        if company_id == 0x065A:  # Marshall Group AB
            return "Marshall audio", "Audio"
        if company_id == 0x027D:  # Huawei Technologies Co., Ltd.
            return "Huawei Nearby", None
        if company_id == 0x09C6:  # Honor Device Co., Ltd.
            return "Honor Nearby", None
        if company_id == 0x079A:  # GuangDong Oppo Mobile Telecommunications Corp.
            return "OPPO Nearby", None
        if company_id == 0x0969:  # Woan Technology (SwitchBot)
            return "SwitchBot", "Smart Home"
        if company_id == 0x0B27:  # Lumi United Technology (Aqara)
            return "Aqara smart home", "Smart Home"
        if company_id == 0x07D0:  # Tuya Global Inc.
            return "Tuya smart home", "Smart Home"

    # 2. Service-UUID & service-data detections.
    if "FEAA" in services:
        return _eddystone_subtype(obj), None
    if "FEED" in services or "FEEC" in services or "FD84" in services:
        return "Tile", None
    if "FE33" in services or "FE65" in services:
        return "Chipolo", "Tracker"
    if "FD5A" in services or "FD44" in services:
        return "Find My target", None
    if "FDEE" in services or "FD21" in services or "FD22" in services:
        return "Huawei Nearby", None
    if "FCF7" in services or "FCF8" in services:
        return "Honor Nearby", None
    if "FE95" in services:
        from .decoders.mibeacon import mibeacon_model_from_service_data

        model = mibeacon_model_from_service_data(obj.get("service_data"))
        return (model or "Xiaomi MiBeacon"), None
    if "FCC0" in services:
        from .decoders.xiaomi import xiaomi_fcc0_device_name

        raw_sd = obj.get("service_data")
        sd_pairs = (
            tuple((str(k), str(v)) for k, v in raw_sd.items())
            if isinstance(raw_sd, dict)
            else ()
        )
        return (xiaomi_fcc0_device_name(sd_pairs) or "Xiaomi HyperOS"), None
    if "FDAA" in services or "FD2D" in services:
        return "Xiaomi HyperOS", None
    if (
        "5A310100000000000000000000000000" in services
        or "5A310200000000000000000000000000" in services
        or "5A310300000000000000000000000000" in services
        or "FEE0" in services
        or "FEE1" in services
    ):
        return "Amazfit / Zepp", "Wearable"
    if "FE1F" in services:
        return "Garmin wearable", "Wearable"
    if "ADABFB006E7D4601BDA2BFFAA68956BA" in services:
        return "Fitbit wearable", "Wearable"
    if (
        "FEBE" in services
        or "FDD2" in services
        or "FC8F" in services
        or "FE21" in services
    ):
        return "Bose audio", "Audio"
    if (
        "FDDF" in services
        or "FC39" in services
        or "FC69" in services
        or "FC7E" in services
    ):
        return "JBL audio", "Audio"
    if "FCCD" in services:
        return "Marshall audio", "Audio"
    if (
        "FD2A" in services
        or "FD82" in services
        or "FCE1" in services
        or "96CC203E506846AD9F56F11C86A42E4C" in services
    ):
        return "Sony audio", "Audio"
    if "FDCE" in services or "FCFE" in services:
        return "Sennheiser audio", "Audio"
    if "FE2C" in services:
        from .decoders.fast_pair import fast_pair_model_from_service_data

        model = fast_pair_model_from_service_data(obj.get("service_data"))
        return (model or "Google Fast Pair"), None
    if "FFF6" in services:
        return "Matter device", None
    if "FCD2" in services:
        return "BTHome sensor", None
    if "FD3D" in services or "CBA20D00224D11E69FB80002A5D5C51B" in services:
        return "SwitchBot", None
    if "FCB9" in services:
        return "Aqara smart home", "Smart Home"
    if "FD50" in services:
        return "Tuya smart home", "Smart Home"
    if "FDCD" in services:
        return "Qingping sensor", None
    if "FD6F" in services:
        return "Exposure Notification", None
    if "1812" in services:
        return "HID peripheral", None
    if "180D" in services:
        return "Heart Rate monitor", None
    if "1826" in services:
        return "Fitness machine", None
    if "184E" in services or "1852" in services or "1853" in services:
        return "LE Audio", None

    return None, None


# ---------- multi-packet merge & classification helpers ----------

_GENERIC_BLE_TYPES: frozenset[str] = frozenset({
    "Apple Continuity",
    "Apple Proximity",
    "Find My target",
    "MS device beacon",
    "Swift Pair",
    "Eddystone",
    "Xiaomi HyperOS",
    "Xiaomi MiBeacon",
    "Google Fast Pair",
    "Huawei Nearby",
    "Honor Nearby",
    "OPPO Nearby",
    "Samsung Continuity",
})

_COARSE_MODEL_BLE_TYPES: frozenset[str] = frozenset({
    "AirPods",
    "Bose audio",
    "Sony audio",
    "JBL audio",
    "Jabra audio",
    "Marshall audio",
    "Sennheiser audio",
    "Garmin wearable",
    "Fitbit wearable",
    "Amazfit / Zepp",
    "Aqara smart home",
    "Tuya smart home",
    "Aruba beacon",
})

_GOVEE_NAME_RE = re.compile(r"^(?:Govee|GVH\d)", re.IGNORECASE)


def _merge_unique_uuids(
    prior_uuids: tuple[str, ...],
    new_uuids: tuple[str, ...],
) -> tuple[str, ...]:
    """Union two UUID tuples preserving first-seen order without duplicates."""
    seen: set[str] = set()
    out: list[str] = []
    for s in (*prior_uuids, *new_uuids):
        key = _normalize_uuid(s)
        if key not in seen:
            seen.add(key)
            out.append(s)
    return tuple(out)


def _merge_service_data(
    prior_sd: tuple[tuple[str, str], ...],
    new_sd: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Dict-merge service_data tuples by normalized UUID key (latest value wins)."""
    if not prior_sd:
        return new_sd
    if not new_sd:
        return prior_sd
    merged: dict[str, tuple[str, str]] = {}
    for k, v in prior_sd:
        merged[_normalize_uuid(k)] = (k, v)
    for k, v in new_sd:
        merged[_normalize_uuid(k)] = (k, v)
    return tuple(merged.values())


def _pick_better_name(prior_name: str | None, new_name: str | None) -> str | None:
    """Keep Complete Local Name over truncated Shortened Local Name, and real
    names over ephemeral Base64 rotating tokens."""
    if not new_name:
        return prior_name
    if not prior_name or prior_name == new_name:
        return new_name
    prior_eph = is_ephemeral_token_name(prior_name)
    new_eph = is_ephemeral_token_name(new_name)
    if new_eph and not prior_eph:
        return prior_name
    if prior_eph and not new_eph:
        return new_name
    # Preserve Complete Local Name when a later ADV_IND carries its shortened prefix.
    if len(new_name) < len(prior_name) and prior_name.lower().startswith(new_name.lower()):
        return prior_name
    return new_name


def _type_specificity_rank(dev_type: str | None) -> int:
    """Rank BLE device type specificity so generic frames never downgrade a
    resolved hardware model across alternating packets or merged rows."""
    if not dev_type:
        return 0
    if dev_type in _GENERIC_BLE_TYPES:
        return 1
    if dev_type in _COARSE_MODEL_BLE_TYPES:
        return 2
    return 3


def _pick_more_specific_type(
    prior_type: str | None,
    new_type: str | None,
) -> str | None:
    if not new_type:
        return prior_type
    if not prior_type:
        return new_type
    if _type_specificity_rank(new_type) < _type_specificity_rank(prior_type):
        return prior_type
    return new_type


def _infer_device_class_from_type(dev_type: str | None) -> str | None:
    """Derive a coarse UI/analytics `device_class` from a resolved BLE `type`."""
    if not dev_type:
        return None
    low = dev_type.lower()
    if (
        low.startswith(("airpods", "beats", "powerbeats"))
        or low.endswith(" audio")
        or low == "le audio"
    ):
        return "Audio"
    if low in ("airtag", "smarttag", "tile", "chipolo", "google find my tracker"):
        return "Tracker"
    if low in ("windows desktop", "windows laptop", "surface hub", "linux"):
        return "Computer"
    if low == "xbox":
        return "Gaming"
    if low in ("windows phone", "apple iphone", "android"):
        return "Phone"
    if low == "apple ipad":
        return "Tablet"
    if low == "windows iot":
        return "IoT"
    if low == "hid peripheral":
        return "Peripheral"
    if low in ("heart rate monitor", "fitness machine", "amazfit / zepp") or low.endswith(" wearable"):
        return "Wearable"
    if (
        low in ("bthome sensor", "qingping sensor")
        or "thermometer" in low
        or "mi flora" in low
        or "temp & humidity" in low
        or "air monitor" in low
    ):
        return "Sensor"
    if (
        low in ("matter device", "switchbot", "homekit")
        or low.endswith(" smart home")
        or "door lock" in low
        or "night light" in low
        or "lamp" in low
        or "kettle" in low
    ):
        return "Smart Home"
    if low in ("aruba ap beacon", "aruba beacon"):
        return "Access Point"
    return None


def _enrich_ble_classification(
    detect_type: str | None,
    detect_dc: str | None,
    *,
    vendor_id: int | None,
    manufacturer_hex: str | None,
    name: str | None,
) -> tuple[str | None, str | None]:
    """Promote decoded Microsoft CDP / Swift Pair hardware types and fill
    missing `device_class` without altering `detect_advertisement()` golden vectors."""
    if vendor_id == _COMPANY_MICROSOFT and manufacturer_hex:
        try:
            blob = bytes.fromhex(manufacturer_hex)
        except ValueError:
            blob = b""
        if len(blob) >= 4:
            sub = blob[2]
            if sub == 0x01 and (detect_type is None or detect_type == "MS device beacon"):
                from .decoders.microsoft_cdp import _CDP_DEVICE_TYPES

                dt_name = _CDP_DEVICE_TYPES.get(blob[3])
                if dt_name:
                    detect_type = dt_name
            elif sub in (0x03, 0x05, 0x06, 0x08) and (
                detect_type is None or detect_type == "Swift Pair"
            ):
                from .decoders.microsoft_cdp import decode_swift_pair

                probe_dev = BLEDevice(
                    identifier="",
                    name=name,
                    vendor=None,
                    vendor_id=vendor_id,
                    services=(),
                    rssi_dbm=None,
                    is_connectable=False,
                    first_seen=datetime.now(timezone.utc),
                    last_seen=datetime.now(timezone.utc),
                    ad_count=1,
                    manufacturer_hex=manufacturer_hex,
                )
                sp = decode_swift_pair(probe_dev)
                model = sp.get("swift_pair.model") if sp else None
                if isinstance(model, str) and model.strip():
                    detect_type = model.strip()
    if detect_dc is None:
        detect_dc = _infer_device_class_from_type(detect_type)
    if detect_dc is None and name:
        detect_dc = _infer_device_class_from_name(name)
    return detect_type, detect_dc


# ---------- line parsing ----------

def _build_device(
    obj: dict[str, Any],
    *,
    vendors: dict[int, str],
    prior: BLEDevice | None,
    now: datetime | None = None,
    member_uuids: dict[str, str] | None = None,
) -> BLEDevice | None:
    """Promote one decoded advertisement object into a BLEDevice.

    ``prior`` carries forward ``first_seen`` and ``ad_count`` when the
    same identifier has been seen before; otherwise the device is new.
    Returns None if the object lacks a usable ``id`` field.
    """
    identifier = obj.get("id")
    if not isinstance(identifier, str):
        return None
    identifier = identifier.lower()

    raw_name = obj.get("name") if isinstance(obj.get("name"), str) else None
    parsed_name = (sanitize_text(raw_name) or None) if raw_name is not None else None
    name = _pick_better_name(prior.name if prior is not None else None, parsed_name)

    rssi_raw = obj.get("rssi_dbm")
    rssi: int | None
    if isinstance(rssi_raw, bool):
        rssi = None
    elif isinstance(rssi_raw, (int, float)):
        rssi = int(rssi_raw)
    else:
        rssi = None
    if rssi is not None and (rssi >= 0 or rssi < -200):
        rssi = None

    if rssi is None:
        rssi_smooth = prior.rssi_smooth if prior is not None else None
    elif prior is not None and prior.rssi_smooth is not None:
        rssi_smooth = int(round(0.4 * rssi + 0.6 * prior.rssi_smooth))
    else:
        rssi_smooth = rssi

    is_connectable = bool(obj.get("is_connectable", False)) or (
        prior.is_connectable if prior is not None else False
    )

    services_raw = obj.get("service_uuids") or []
    new_services = (
        tuple(s for s in services_raw if isinstance(s, str))
        if isinstance(services_raw, list)
        else ()
    )
    services = _merge_unique_uuids(
        prior.services if prior is not None else (),
        new_services,
    )

    raw_svc_data = obj.get("service_data")
    new_service_data = (
        tuple(
            (k, v)
            for k, v in raw_svc_data.items()
            if isinstance(k, str) and isinstance(v, str)
        )
        if isinstance(raw_svc_data, dict)
        else ()
    )
    service_data = _merge_service_data(
        prior.service_data if prior is not None else (),
        new_service_data,
    )

    vendor_id_raw = obj.get("manufacturer_id")
    vendor_id: int | None
    if isinstance(vendor_id_raw, bool):
        vendor_id = None
    elif isinstance(vendor_id_raw, (int, float)):
        vendor_id = int(vendor_id_raw)
    else:
        vendor_id = None
    if vendor_id is None and prior is not None:
        vendor_id = prior.vendor_id

    raw_mfg_hex = obj.get("manufacturer_hex")
    if isinstance(raw_mfg_hex, str) and raw_mfg_hex:
        mfg_hex: str | None = raw_mfg_hex
    else:
        mfg_hex = prior.manufacturer_hex if prior is not None else None

    vendor: str | None = None
    # Brand-priority service UUIDs (checked across BOTH services and service_data
    # keys) override non-SIG manufacturer prefixes that collide with unrelated
    # SIG company IDs (e.g. Bose FEBE/FDD2 vs 0x0901).
    for svc in (*services, *(k for k, _ in service_data)):
        hit = _BRAND_PRIORITY_SERVICE_UUIDS.get(_normalize_uuid(svc))
        if hit is not None:
            vendor = hit
            break
    # Govee thermometers/lights use non-SIG CID 0x0001 (SIG-assigned to Nokia)
    # or 0xEC88; prefer Govee brand when the localName matches Govee/GVH.
    if vendor is None and name and _GOVEE_NAME_RE.match(name) and vendor_id in (None, 0x0001, 0xEC88):
        vendor = "Govee"
    if vendor is None:
        vendor = lookup_vendor(vendor_id, vendors)
    if vendor is None and services:
        if member_uuids is None:
            member_uuids = load_member_uuids()
        vendor = lookup_member_vendor(services, member_uuids)
    if vendor is None and service_data:
        sd_keys = tuple(k for k, _ in service_data)
        if member_uuids is None:
            member_uuids = load_member_uuids()
        vendor = lookup_member_vendor(sd_keys, member_uuids)
    if vendor is None and name:
        vendor = lookup_name_vendor(name)
    if vendor is None and prior is not None:
        vendor = prior.vendor

    if now is None:
        now = datetime.now(timezone.utc)
    first_seen = prior.first_seen if prior is not None else now
    ad_count = prior.ad_count + 1 if prior is not None else 1

    # Schema-3 fields (helper-supplied) win over Python-side detection; run
    # Python detection on the MERGED view so split ADV_IND + SCAN_RSP packets
    # (e.g. Samsung 0x0075 + FD5A SmartTag) classify accurately without flicker.
    raw_type = obj.get("type")
    raw_dc = obj.get("device_class")
    detect_type: str | None = raw_type if isinstance(raw_type, str) else None
    detect_dc: str | None = raw_dc if isinstance(raw_dc, str) else None
    if detect_type is None and detect_dc is None:
        merged_obj: dict[str, Any] = {
            "name": name,
            "manufacturer_id": vendor_id,
            "manufacturer_hex": mfg_hex,
            "service_uuids": list(services),
            "service_data": dict(service_data),
        }
        detect_type, detect_dc = detect_advertisement(merged_obj)
    detect_type, detect_dc = _enrich_ble_classification(
        detect_type,
        detect_dc,
        vendor_id=vendor_id,
        manufacturer_hex=mfg_hex,
        name=name,
    )
    if detect_type is None and service_data:
        from .decoders.xiaomi import xiaomi_fcc0_device_name

        fcc0_name = xiaomi_fcc0_device_name(service_data)
        if fcc0_name:
            detect_type = fcc0_name
    if prior is not None:
        detect_type = _pick_more_specific_type(prior.type, detect_type)
        if detect_dc is None:
            detect_dc = prior.device_class
    if detect_dc is None:
        detect_dc = _infer_device_class_from_type(detect_type) or _infer_device_class_from_name(name)

    raw_tx = obj.get("tx_power_dbm")
    if isinstance(raw_tx, bool):
        tx_power: int | None = None
    elif isinstance(raw_tx, (int, float)):
        tx_power = int(raw_tx)
    else:
        tx_power = None
    if tx_power is None and prior is not None:
        tx_power = prior.tx_power_dbm

    raw_solicited = obj.get("solicited_service_uuids")
    new_solicited = (
        tuple(s for s in raw_solicited if isinstance(s, str))
        if isinstance(raw_solicited, list)
        else ()
    )
    solicited = _merge_unique_uuids(
        prior.solicited_service_uuids if prior is not None else (),
        new_solicited,
    )

    raw_overflow = obj.get("overflow_service_uuids")
    new_overflow = (
        tuple(s for s in raw_overflow if isinstance(s, str))
        if isinstance(raw_overflow, list)
        else ()
    )
    overflow = _merge_unique_uuids(
        prior.overflow_service_uuids if prior is not None else (),
        new_overflow,
    )

    return BLEDevice(
        identifier=identifier,
        name=name,
        vendor=vendor,
        vendor_id=vendor_id,
        services=services,
        rssi_dbm=rssi,
        rssi_smooth=rssi_smooth,
        is_connectable=is_connectable,
        first_seen=first_seen,
        last_seen=now,
        ad_count=ad_count,
        type=detect_type,
        device_class=detect_dc,
        manufacturer_hex=mfg_hex,
        service_data=service_data,
        tx_power_dbm=tx_power,
        solicited_service_uuids=solicited,
        overflow_service_uuids=overflow,
    )


def _build_connected_device(
    obj: dict[str, Any],
    *,
    prior: BLEDevice | None,
    ouis: dict[str, str] | None = None,
    ouis_ma_m: dict[str, str] | None = None,
    ouis_ma_s: dict[str, str] | None = None,
    now: datetime | None = None,
) -> BLEDevice | None:
    """Promote a `{"connected": true, ...}` line into a BLEDevice.

    The advertisement-side ``manufacturer_id`` is unavailable here (the
    helper sources connected rows from IOBluetoothDevice, not from a
    BLE scan), so ``vendor_id`` always stays None. Vendor itself is
    looked up from the BT MAC's OUI prefix when we can — that's the
    only public-data path we have, and it cleanly identifies Apple's
    own peripherals (Magic Keyboard / Trackpad / Mouse / AirPods) plus
    the major third-party headphone / accessory vendors. ``type`` /
    ``device_class`` stay blank — those come from advertisement byte
    parsing which is not run on connected entries.
    """
    identifier = obj.get("id")
    if not isinstance(identifier, str):
        return None
    identifier = identifier.lower()

    raw_name = obj.get("name") if isinstance(obj.get("name"), str) else None
    name = (sanitize_text(raw_name) or None) if raw_name is not None else None
    if name is None and prior is not None:
        name = prior.name

    services_raw = obj.get("service_uuids") or []
    if isinstance(services_raw, list):
        services = tuple(s for s in services_raw if isinstance(s, str))
    else:
        services = ()
    if not services and prior is not None:
        services = prior.services

    vendor: str | None = None
    if ouis or ouis_ma_m or ouis_ma_s:
        vendor = lookup_oui_vendor(
            identifier,
            ma_l=ouis,
            ma_m=ouis_ma_m,
            ma_s=ouis_ma_s,
        )
    # Connected-side name-pattern fallback. Magic Keyboard / AirPods /
    # MX Master / etc. arriving over IOBluetooth with a name but no
    # OUI-table hit can still resolve via brand-prefix matching.
    if vendor is None and name:
        vendor = lookup_name_vendor(name)
    if vendor is None and prior is not None:
        vendor = prior.vendor

    if now is None:
        now = datetime.now(timezone.utc)
    first_seen = prior.first_seen if prior is not None else now

    inferred_dc = (
        prior.device_class if prior is not None and prior.device_class
        else _infer_device_class_from_name(name)
    )
    return BLEDevice(
        identifier=identifier,
        name=name,
        vendor=vendor,
        vendor_id=None,
        services=services,
        rssi_dbm=None,
        is_connectable=True,
        first_seen=first_seen,
        last_seen=now,
        ad_count=0,
        is_connected=True,
        device_class=inferred_dc,
    )


def update_from_line(
    devices: dict[str, BLEDevice],
    line: str,
    *,
    vendors: dict[int, str],
    now: datetime | None = None,
    connected: dict[str, BLEDevice] | None = None,
    ouis: dict[str, str] | None = None,
    ouis_ma_m: dict[str, str] | None = None,
    ouis_ma_s: dict[str, str] | None = None,
    member_uuids: dict[str, str] | None = None,
) -> str | None:
    """Apply one JSONL line to the device map, in place.

    The optional ``connected`` dict, when supplied, is a parallel store
    for ``retrieveConnectedPeripherals`` snapshots. Connected entries
    skip ``devices`` entirely — they have no RSSI, no UUID rotation, no
    fuzzy-merge involvement, and a different lifecycle (pruned by the
    helper's ``connected_snapshot`` sentinel rather than by TTL). When
    ``connected`` is None, ``connected:true`` and ``connected_snapshot``
    lines are silently dropped — preserves the schema-2 caller surface.

    Returns:
        - ``"permission_denied"`` if the line was a permission error
          from the helper.
        - ``"error"`` if the line was a non-permission error.
        - ``None`` for any other case (valid advertisement, valid
          connected line, valid snapshot sentinel, or malformed line).
    """
    try:
        obj = json.loads(line)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    if "error" in obj:
        err = str(obj.get("error", "")).lower()
        if "unauthor" in err:
            return "permission_denied"
        return "error"

    # Connected-snapshot sentinel: the helper just finished one round
    # of retrieveConnectedPeripherals; prune entries whose IDs are not
    # in the supplied id list. An empty list means "no connected
    # peripherals right now" — clear the dict entirely.
    if obj.get("connected_snapshot") is True:
        if connected is None:
            return None
        ids_raw = obj.get("ids") or []
        if not isinstance(ids_raw, list):
            return None
        keep = {str(i).lower() for i in ids_raw if isinstance(i, str)}
        for key in list(connected.keys()):
            if key not in keep:
                del connected[key]
        return None

    # Connected-peripheral row: route to the parallel dict and never
    # the advertising one.
    if obj.get("connected") is True:
        if connected is None:
            return None
        identifier = obj.get("id")
        if not isinstance(identifier, str):
            return None
        key = identifier.lower()
        prior = connected.get(key)
        device = _build_connected_device(
            obj,
            prior=prior,
            ouis=ouis,
            ouis_ma_m=ouis_ma_m,
            ouis_ma_s=ouis_ma_s,
            now=now,
        )
        if device is not None:
            connected[key] = device
        return None

    identifier = obj.get("id")
    if not isinstance(identifier, str):
        return None
    key = identifier.lower()
    prior = devices.get(key)
    device = _build_device(
        obj, vendors=vendors, prior=prior, now=now,
        member_uuids=member_uuids,
    )
    if device is not None:
        devices[key] = device
    return None


# ---------- expiry + fuzzy merge ----------

def expire_devices(
    devices: dict[str, BLEDevice],
    *,
    now: datetime,
    ttl_s: float,
) -> dict[str, BLEDevice]:
    """Return a new map with entries last-seen earlier than ``ttl_s``
    seconds before ``now`` removed.
    """
    return {
        k: v for k, v in devices.items()
        if (now - v.last_seen).total_seconds() <= ttl_s
    }


# Cluster-fingerprint thresholds. Read by BOTH `merge_for_display`
# (the live BLE panel's row folder) AND `BLEPoller._assign_to_cluster`
# (the v1.8.0 transition-event merger). Sharing the constants keeps
# the BLE panel's `(merged N)` view and the events modal's
# cluster-keyed events in sync — a future tuning pass touches one
# place and both code paths follow.
_RSSI_WINDOW_DB: int = 10
_PERSONALIZED_NAME_RSSI_WINDOW_DB: int = 25
_JACCARD_THRESHOLD: float = 0.5
_CONCURRENT_OVERLAP_S: float = 2.0


def _ble_static_identity(d: BLEDevice) -> str | None:
    """Authoritative per-device static identity across MAC/UUID rotations."""
    sd_id = service_data_identity(d.service_data)
    if sd_id:
        return sd_id
    if not d.manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(d.manufacturer_hex)
    except ValueError:
        return None
    if d.vendor_id == 0x0499 and len(blob) >= 26 and blob[2] == 0x05:
        mac = ":".join(f"{b:02x}" for b in blob[20:26])
        return f"ruuvi:{mac}"
    if d.vendor_id == _COMPANY_APPLE and len(blob) >= 25:
        i = 2
        while i + 1 < len(blob):
            st, ln = blob[i], blob[i + 1]
            start, end = i + 2, i + 2 + ln
            if end > len(blob):
                break
            if st == 0x02 and ln == 0x15:
                u = blob[start : start + 16].hex()
                major = (blob[start + 16] << 8) | blob[start + 17]
                minor = (blob[start + 18] << 8) | blob[start + 19]
                return f"ibeacon:{u}:{major}:{minor}"
            i = end
    return None


def _ble_discriminator(d: BLEDevice) -> str | None:
    """Cryptographic/session discriminator proving two unnamed devices are
    distinct physical radios when their discriminators disagree."""
    if not d.manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(d.manufacturer_hex)
    except ValueError:
        return None
    # Microsoft CDP 0x01: 4-byte salt + device_hash (bytes 10..).
    if d.vendor_id == _COMPANY_MICROSOFT and len(blob) >= 14 and blob[2] == 0x01:
        return "mscdp:" + blob[10:].hex()
    if d.vendor_id == _COMPANY_APPLE and len(blob) >= 4:
        i = 2
        appleid_hash: str | None = None
        findmy_key: str | None = None
        airplay_id: str | None = None
        prox_id: str | None = None
        proxpair_id: str | None = None
        while i + 1 < len(blob):
            st, ln = blob[i], blob[i + 1]
            start, end = i + 2, i + 2 + ln
            if end > len(blob):
                break
            if st == 0x10 and ln >= 5:
                appleid_hash = "appleid:" + blob[start + 2 : end].hex()
            elif st == 0x12 and ln >= 25:
                findmy_key = "findmy:" + blob[start + 2 : start + 25].hex()
            elif st == 0x09 and ln >= 6:
                # AirPlay Target carries the device's IPv4 + rotating seed.
                airplay_id = "airplay:" + blob[start:end].hex()
            elif st == 0x16 and ln >= 6:
                # Nearby Action / Apple Proximity carries an 8-byte auth token.
                prox_id = "prox:" + blob[start:end].hex()
            elif st == 0x07 and ln >= 12:
                # Proximity Pairing carries model ID + encrypted per-device tail.
                proxpair_id = (
                    "proxpair:"
                    + blob[start + 1 : start + 3].hex()
                    + ":"
                    + blob[start + 9 : end].hex()
                )
            i = end
        return findmy_key or airplay_id or prox_id or proxpair_id or appleid_hash
    return None


def _are_concurrently_active(a: BLEDevice, b: BLEDevice) -> bool:
    """True when two unnamed identifiers are provably transmitting
    simultaneously (overlapping multi-packet lifespans), which rules out a
    sequential single-radio RPA rotation."""
    if a.ad_count < 2 or b.ad_count < 2:
        return False
    lo = max(a.first_seen, b.first_seen)
    hi = min(a.last_seen, b.last_seen)
    overlap_s = (hi - lo).total_seconds()
    if overlap_s >= _CONCURRENT_OVERLAP_S:
        return True
    return overlap_s >= 0.0 and abs((a.last_seen - b.last_seen).total_seconds()) <= 3.0


def _services_jaccard_ok(
    s1: set[str] | frozenset[str],
    s2: set[str] | frozenset[str],
    threshold: float = _JACCARD_THRESHOLD,
) -> bool:
    if not s1 and not s2:
        return True
    union = s1 | s2
    if not union:
        return True
    return (len(s1 & s2) / len(union)) >= threshold

# Payload-equality rotation fusion (v1.11.x). A privacy-rotating device
# keeps its manufacturer-data payload across MAC/UUID rotations, while the
# rotation changes the RSSI enough to slip the window above — so two
# adverts that share an identical, non-trivial manufacturer payload are the
# SAME physical device regardless of signal. Verified empirically: for
# Huami/Xiaomi (and every non-Apple vendor in real captures) a given payload
# maps to ONE device. Apple is the sole exception — its Continuity status
# frames are GENERIC (one payload broadcast by dozens of distinct devices),
# so fusing on Apple payloads would merge real devices; Apple is excluded.
# `_PAYLOAD_FUSE_MIN_HEXLEN` skips header-only / near-empty frames (the
# 2-byte company-id prefix is 4 hex chars; require at least a 2-byte body).
# `_PAYLOAD_FUSE_MAX_ACTIVE` is the over-merge backstop: a single rotating
# device has ~1–2 concurrently-active rotations, so a payload shared by more
# than this many ACTIVE members is treated as generic and not fused.
_PAYLOAD_FUSE_MIN_HEXLEN: int = 8
_PAYLOAD_FUSE_MAX_ACTIVE: int = 6

# Advertising-device seens fired within this many seconds of the
# poller's first tick are tagged `at_launch=True`, so the events modal
# can fold the startup census (every device already in the room when
# diting launches) into one expandable summary row. Connected
# peripherals are exempt — a bonded peripheral present at start is
# high-signal, never census, and always carries at_launch=False.
_LAUNCH_WARMUP_S: float = 12.0


def _fingerprint_matches(
    state: BLEDevice,
    *,
    anchor_vendor_id: int | None,
    anchor_name: str | None,
    anchor_rssi: int,
    cluster_services: frozenset[str] | set[str],
    anchor_type: str | None = None,
    anchor_device_class: str | None = None,
    enforce_unnamed_type_match: bool = False,
    rssi_window_db: int = _RSSI_WINDOW_DB,
    jaccard_threshold: float = _JACCARD_THRESHOLD,
) -> bool:
    """Return True when ``state`` should join a cluster with the given
    anchor. Pure function — same logic both `merge_for_display` and
    the transition-event merger use, so the BLE panel and the events
    modal agree on "same physical device".

    Devices where both ``vendor_id`` and ``name`` are None are flagged
    unmergeable — matches `merge_for_display`'s existing exception.
    """
    if state.vendor_id is None and state.name is None:
        return False
    if state.vendor_id != anchor_vendor_id:
        return False
    if state.name != anchor_name:
        return False
    if enforce_unnamed_type_match and state.name is None:
        if state.type != anchor_type or state.device_class != anchor_device_class:
            return False
    state_rssi = (
        state.rssi_smooth if state.rssi_smooth is not None
        else (state.rssi_dbm if state.rssi_dbm is not None else -200)
    )
    if abs(state_rssi - anchor_rssi) > rssi_window_db:
        return False
    # Jaccard overlap on service UUIDs. Skip when both sides have no
    # services advertised — the prior RSSI + (vendor, name) check is
    # already a strong indicator, and many BLE rows (iBeacon, Apple
    # Continuity) advertise no service UUIDs at all.
    state_services = set(state.services)
    if not cluster_services and not state_services:
        return True
    union = cluster_services | state_services
    inter = cluster_services & state_services
    if not union:
        return True
    return (len(inter) / len(union)) >= jaccard_threshold


def _payload_fuses(
    state: BLEDevice,
    *,
    anchor_vendor_id: int | None,
    anchor_name: str | None,
    anchor_mfg_hex: str | None,
    active_members: int,
    max_active: int = _PAYLOAD_FUSE_MAX_ACTIVE,
) -> bool:
    """Strong same-physical-device test for rotation fusion: an identical,
    non-trivial manufacturer payload under the same vendor (allowing one side
    to lack a SCAN_RSP name).

    Unlike `_fingerprint_matches`, this IGNORES RSSI — a rotation that
    drifts the signal past the window still fuses, because the payload is
    a stable per-device token. Excludes Apple (whose Continuity status
    payloads are shared across many devices) and caps the active-member
    count so a generic non-Apple payload can't snowball into one cluster.
    """
    if state.vendor_id is None and state.name is None:
        return False
    if state.vendor_id != anchor_vendor_id:
        return False
    if state.name is not None and anchor_name is not None and state.name != anchor_name:
        return False
    if state.vendor_id == _COMPANY_APPLE:
        return False
    h = state.manufacturer_hex
    if not h or len(h) < _PAYLOAD_FUSE_MIN_HEXLEN:
        return False
    if anchor_mfg_hex is None or h != anchor_mfg_hex:
        return False
    if active_members >= max_active:
        return False
    return True


def merge_for_display(
    devices: list[BLEDevice],
    *,
    rssi_window_db: int = _RSSI_WINDOW_DB,
) -> list[BLEDevice]:
    """Fold rotated-UUID duplicates while preventing office over-aggregation.

    Fusion priority:
      1. Authoritative static identities (`service_data_identity()` such as
         MiBeacon MAC, Ruuvi MAC, iBeacon UUID+major+minor) — RSSI-independent.
      2. Connected devices sharing a non-empty normalized name.
      3. Non-Apple identical non-trivial `manufacturer_hex` (capped at
         `_PAYLOAD_FUSE_MAX_ACTIVE`, tolerating missing SCAN_RSP name on one side).
      4. Same-vendor identical personalized names within `±25 dB` (left/right
         earbuds and charging case).
      5. Unnamed RSSI window (`±rssi_window_db`) guarded by service-UUID
         Jaccard overlap, non-conflicting cryptographic discriminators
         (`ms_cdp.device_hash`, `nearby_info.appleid_hash`, `find_my.key_fragment`),
         and non-concurrent advertising lifespans.
    """
    out: list[BLEDevice] = []

    def _key(d: BLEDevice) -> int:
        if d.rssi_smooth is not None:
            return d.rssi_smooth
        if d.rssi_dbm is not None:
            return d.rssi_dbm
        return -200

    # 1) Authoritative static identity fusion first (before unmergeable check,
    #    so payload-less MiBeacon FE95 / Ruuvi / iBeacon rows always fold).
    static_groups: dict[str, list[BLEDevice]] = {}
    after_static: list[BLEDevice] = []
    for d in devices:
        sid = _ble_static_identity(d)
        if sid is not None:
            static_groups.setdefault(sid, []).append(d)
        else:
            after_static.append(d)
    for members in static_groups.values():
        if len(members) > 1:
            out.append(_fold_cluster(members))
        else:
            after_static.append(members[0])

    # 2) Connected devices with the same non-empty name collapse together even
    #    when one entry came from retrieveConnectedPeripherals (vendor_id=None)
    #    and another from a live advertisement (vendor_id=76).
    connected_names: set[str] = {
        d.name.strip().lower()
        for d in after_static
        if d.is_connected and d.name and d.name.strip()
    }
    connected_groups: dict[str, list[BLEDevice]] = {}
    after_connected: list[BLEDevice] = []
    for d in after_static:
        norm_name = d.name.strip().lower() if d.name and d.name.strip() else None
        if norm_name is not None and norm_name in connected_names:
            connected_groups.setdefault(norm_name, []).append(d)
        else:
            after_connected.append(d)

    for members in connected_groups.values():
        out.append(_fold_cluster(members) if len(members) > 1 else members[0])

    # 3) Non-Apple identical manufacturer_hex fusion (RSSI-independent, allowing
    #    one side to omit SCAN_RSP name).
    by_payload: dict[tuple[int | None, str], list[BLEDevice]] = {}
    after_payload: list[BLEDevice] = []
    for d in after_connected:
        h = d.manufacturer_hex
        if (
            d.vendor_id is not None
            and d.vendor_id != _COMPANY_APPLE
            and h is not None
            and len(h) >= _PAYLOAD_FUSE_MIN_HEXLEN
        ):
            by_payload.setdefault((d.vendor_id, h), []).append(d)
        else:
            after_payload.append(d)
    for members in by_payload.values():
        distinct_names = {m.name for m in members if m.name}
        if (
            2 <= len(members) <= _PAYLOAD_FUSE_MAX_ACTIVE
            and len(distinct_names) <= 1
        ):
            out.append(_fold_cluster(members))
        else:
            after_payload.extend(members)

    # 4) Bucket remaining devices by (vendor_id, name, type, device_class).
    bucket_groups: dict[
        tuple[int | None, str | None, str | None, str | None],
        list[BLEDevice],
    ] = {}
    unmergeable: list[BLEDevice] = []
    for d in after_payload:
        if d.vendor_id is None and d.name is None:
            unmergeable.append(d)
            continue
        # Short 2-byte nearby Find My status beacons (`4c001202....`) carry
        # zero per-device identity; fuzzy-merging them by RSSI collapses
        # dozens of unrelated people's Apple devices into one fake cluster.
        if (
            d.name is None
            and d.type == "Find My target"
            and _ble_discriminator(d) is None
        ):
            unmergeable.append(d)
            continue
        if d.name is None:
            bkey = (d.vendor_id, None, d.type, d.device_class)
        else:
            bkey = (d.vendor_id, d.name, None, None)
        bucket_groups.setdefault(bkey, []).append(d)

    for bkey, group in bucket_groups.items():
        is_named = bkey[1] is not None
        is_personalized = is_named and not is_ephemeral_token_name(bkey[1])
        effective_window = (
            max(rssi_window_db, _PERSONALIZED_NAME_RSSI_WINDOW_DB)
            if is_personalized
            else rssi_window_db
        )
        remaining = sorted(group, key=_key, reverse=True)
        # Partition greedily while respecting RSSI window, service-UUID Jaccard,
        # cryptographic discriminator equality, and non-concurrent lifespans.
        clusters: list[tuple[list[BLEDevice], int, set[str], str | None]] = []
        for cand in remaining:
            cand_rssi = _key(cand)
            cand_svcs = set(cand.services)
            cand_disc = None if is_named else _ble_discriminator(cand)
            placed = False
            for members, anchor_rssi, cluster_svcs, cluster_disc in clusters:
                if abs(anchor_rssi - cand_rssi) > effective_window:
                    continue
                if not _services_jaccard_ok(cluster_svcs, cand_svcs):
                    continue
                if not is_named:
                    if (
                        cand_disc is not None
                        and cluster_disc is not None
                        and cand_disc != cluster_disc
                    ):
                        continue
                    if any(_are_concurrently_active(cand, m) for m in members):
                        continue
                members.append(cand)
                cluster_svcs.update(cand_svcs)
                placed = True
                break
            if not placed:
                clusters.append(([cand], cand_rssi, set(cand_svcs), cand_disc))
        for members, _, _, _ in clusters:
            out.append(_fold_cluster(members) if len(members) > 1 else members[0])

    out.extend(unmergeable)
    out.sort(key=_key, reverse=True)
    return out


def _fold_cluster(cluster: list[BLEDevice]) -> BLEDevice:
    """Combine cluster members into one merged BLEDevice.

    Uses the strongest-RSSI entry for signal metrics and the earliest-`first_seen`
    member for a sticky `identifier` (with strongest-RSSI tie-break so synthetic
    same-timestamp fixtures stay deterministic), preventing ±1 dB RSSI jitter
    from wiping `BLEHistory` or jumping the TUI cursor.
    """
    def _rssi_of(d: BLEDevice) -> int:
        if d.rssi_smooth is not None:
            return d.rssi_smooth
        if d.rssi_dbm is not None:
            return d.rssi_dbm
        return -200

    primary = max(cluster, key=_rssi_of)
    sticky_id = min(
        cluster,
        key=lambda d: (d.first_seen, -_rssi_of(d), d.identifier),
    ).identifier

    services: tuple[str, ...] = ()
    solicited: tuple[str, ...] = ()
    overflow: tuple[str, ...] = ()
    service_data: tuple[tuple[str, str], ...] = ()
    best_name: str | None = primary.name
    best_type: str | None = primary.type
    for d in cluster:
        services = _merge_unique_uuids(services, d.services)
        solicited = _merge_unique_uuids(solicited, d.solicited_service_uuids)
        overflow = _merge_unique_uuids(overflow, d.overflow_service_uuids)
        service_data = _merge_service_data(service_data, d.service_data)
        best_name = _pick_better_name(best_name, d.name)
        best_type = _pick_more_specific_type(best_type, d.type)
    best_vendor = primary.vendor or next((d.vendor for d in cluster if d.vendor), None)
    best_vid = primary.vendor_id if primary.vendor_id is not None else next(
        (d.vendor_id for d in cluster if d.vendor_id is not None), None
    )
    best_dc = (
        primary.device_class
        or next((d.device_class for d in cluster if d.device_class), None)
        or _infer_device_class_from_type(best_type)
        or _infer_device_class_from_name(best_name)
    )
    best_mfg = primary.manufacturer_hex or next(
        (d.manufacturer_hex for d in cluster if d.manufacturer_hex), None
    )
    best_tx = primary.tx_power_dbm if primary.tx_power_dbm is not None else next(
        (d.tx_power_dbm for d in cluster if d.tx_power_dbm is not None), None
    )
    return replace(
        primary,
        identifier=sticky_id,
        name=best_name,
        vendor=best_vendor,
        vendor_id=best_vid,
        type=best_type,
        device_class=best_dc,
        manufacturer_hex=best_mfg,
        tx_power_dbm=best_tx,
        is_connectable=any(d.is_connectable for d in cluster),
        is_connected=any(d.is_connected for d in cluster),
        services=services,
        solicited_service_uuids=solicited,
        overflow_service_uuids=overflow,
        service_data=service_data,
        ad_count=sum(d.ad_count for d in cluster),
        merged_count=len(cluster),
        first_seen=min(d.first_seen for d in cluster),
        last_seen=max(d.last_seen for d in cluster),
    )


# ---------- transition-event cluster state ----------

@dataclass
class _BLECluster:
    """Per-cluster bookkeeping for the v1.8.0 transition-event merger.

    A cluster represents one physical device's session across many
    privacy-rotated identifiers (Apple Continuity / Microsoft CDP).
    Members join via `BLEPoller._assign_to_cluster` using the same
    fingerprint `merge_for_display` uses, so the BLE panel and the
    events modal agree on "same device".

    The cluster is destroyed once `active_members` is empty — the
    poller fires one `BLEDeviceLeftEvent` at that point. If the
    physical device returns later under a new identifier, no
    existing cluster matches (the prior one is gone) and a fresh
    cluster + fresh `BLEDeviceSeenEvent` fire.
    """
    cluster_id: str
    representative_id: str
    vendor_id: int | None
    name: str | None
    anchor_rssi: int
    service_uuids: set[str]
    members: set[str]
    active_members: set[str]
    first_seen: datetime
    last_seen: datetime | None = None
    # The anchor's manufacturer payload (schema-4+), used by the
    # payload-equality rotation-fusion path. None for older schemas.
    anchor_mfg_hex: str | None = None
    anchor_type: str | None = None
    anchor_device_class: str | None = None
    anchor_static_id: str | None = None
    anchor_discriminator: str | None = None
    anchor_vendor: str | None = None
    anchor_service_data_id: str | None = None


# ---------- poller ----------

class BLEPoller:
    """Background driver around ``diting-tianer ble-scan``.

    Single-use: call :meth:`events` once and iterate the resulting
    async generator. On generator close (consumer breaks out, or the
    surrounding asyncio task is cancelled) the helper subprocess is
    terminated and the internal tasks are awaited.

    The optional ``_spawn`` constructor argument is a test seam: when
    set, it replaces the production ``asyncio.create_subprocess_exec``
    call with a callable that returns a process-shaped object whose
    ``stdout`` is an async-iterable of bytes lines and whose ``wait``
    coroutine resolves to a return code.
    """

    def __init__(
        self,
        helper_path: str,
        *,
        ttl_s: float = 30.0,
        # 2 s strikes a balance: long enough that BLE's per-packet 5–
        # 15 dB RSSI jitter can be smoothed away by the EMA in
        # _build_device, short enough that a new device shows up
        # within "feels live". 1 s caused neighbouring rows to swap
        # on every render even when nothing real had changed.
        snapshot_interval_s: float = 2.0,
        # Anonymous-advert presence gate. An identifier whose first
        # observation has no helper-given `name` must be observed
        # for at least this many seconds (i.e. graduate from PENDING
        # to PRESENT) before BLEDeviceSeenEvent fires. 5 s default
        # kills single-packet ghost flicker (the dominant source of
        # `seen_for=0s` events in dense RF) while keeping legitimate
        # walk-bys (5-30 s typical) and static nearby devices.
        # Named adverts and connected peripherals bypass the gate
        # — they're already high-confidence. 0 disables the gate
        # entirely, restoring the original record-everything contract.
        presence_gate_s: float = 5.0,
        # v1.8.0: collapse privacy-rotated identifiers into one
        # cluster for transition-event emission. When True (default),
        # one physical device that rotates through N identifiers
        # fires exactly one seen + one left across its session. When
        # False, the pre-v1.8.0 per-identifier firehose is preserved.
        # The DITING_BLE_EVENT_MERGER=0 env var sets this to False
        # when no explicit kwarg is supplied — escape hatch for
        # security audits and per-identifier debugging.
        enable_cluster_merger: bool | None = None,
        vendors: dict[int, str] | None = None,
        ouis: dict[str, str] | None = None,
        member_uuids: dict[str, str] | None = None,
        max_history_ids: int = 16384,
        _spawn: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        self._helper_path = helper_path
        self._ttl_s = ttl_s
        self._snapshot_interval_s = snapshot_interval_s
        self._presence_gate_s = presence_gate_s
        self._max_history_ids = max(1, max_history_ids)
        # Resolve cluster-merger toggle. Kwarg wins over env so tests
        # are deterministic. `DITING_BLE_EVENT_MERGER=0` (or `false`
        # / `no`, case-insensitive) disables; anything else (including
        # unset) keeps default True.
        if enable_cluster_merger is None:
            env_val = os.environ.get("DITING_BLE_EVENT_MERGER", "").strip().lower()
            enable_cluster_merger = env_val not in ("0", "false", "no")
        self._enable_cluster_merger = enable_cluster_merger
        # v1.8.0 cluster index. _clusters keyed on a cluster_id (uuid4
        # generated at cluster creation); _identifier_to_cluster is a
        # reverse-lookup so TTL eviction can find the parent cluster
        # in O(1) without scanning every cluster's members set.
        self._clusters: dict[str, _BLECluster] = {}
        self._identifier_to_cluster: dict[str, str] = {}
        self._vendors: dict[int, str] | None = vendors
        self._ouis: dict[str, str] | None = ouis
        self._ouis_ma_m: dict[str, str] | None = None
        self._ouis_ma_s: dict[str, str] | None = None
        self._member_uuids: dict[str, str] | None = member_uuids
        self._devices: dict[str, BLEDevice] = {}
        # Currently-connected peripherals from the helper's
        # retrieveConnectedPeripherals snapshot. Lives in a parallel
        # dict because (a) entries have no RSSI / UUID-rotation, (b)
        # they are pruned by the helper's "connected_snapshot" sentinel
        # rather than the advertising-side TTL, and (c) merge_for_display
        # never sees them — they have stable identities.
        self._connected: dict[str, BLEDevice] = {}
        # Snapshot of previously seen connected peripherals so disconnecting a
        # bonded peripheral emits BLEDeviceLeftEvent and reconnecting re-emits seen.
        self._connected_active: dict[str, BLEDevice] = {}
        # Identifiers we've already emitted a `seen` event for this
        # session. Used to gate `BLEDeviceSeenEvent` so a single
        # advertisement → exactly one seen event regardless of how
        # many subsequent snapshot ticks observe the same device.
        # Includes BOTH the advertising path and the connected path
        # so a peripheral that connects then disappears doesn't
        # double-emit.
        self._seen_identifiers: dict[str, None] = {}
        # Identifiers in PENDING — observed at least once, but their
        # first observation was anonymous (no helper-given `name`)
        # so they're holding for the presence-gate window before
        # graduating to PRESENT. Maps identifier → wall-clock time of
        # the first observation. Entries are removed on graduation
        # (moved to `_seen_identifiers`) OR on silent eviction
        # (identifier disappears from `_devices` before the gate
        # matures — no events emitted, identifier returns to INIT).
        self._pending_seen: dict[str, datetime] = {}
        # Identifiers we've already emitted a `left` event for, mapped to
        # their departure timestamp. Short edge-of-range flaps (< 600 s) stay
        # silent; once `_REARRIVAL_COOLDOWN_S` elapses, the identifier is
        # cleared from both `_departed_identifiers` and `_seen_identifiers` so
        # static-UUID devices returning hours later emit fresh transitions.
        self._departed_identifiers: dict[str, datetime] = {}
        # Transition events (BLEDeviceSeenEvent / BLEDeviceLeftEvent)
        # accumulated during a tick. Consumers call `drain_transitions()`
        # after receiving each `BLEScanUpdate` to pull them — keeps
        # `events()` mono-typed (snapshots only) so existing tests /
        # consumers don't have to filter the iterator.
        self._pending_transitions: deque[Any] = deque(maxlen=2000)
        # Wall-clock of the poller's first transition tick, anchored
        # lazily from the first snapshot's `now`. Seens within
        # `_LAUNCH_WARMUP_S` of it carry `at_launch=True`.
        self._started_at: datetime | None = None
        self._queue: asyncio.Queue[BLEScanUpdate] = asyncio.Queue(maxsize=64)
        self._proc: Any = None
        self._permission_state: str = "unknown"
        self._tasks: list[asyncio.Task[Any]] = []
        self._stopped = False
        self._spawn_override = _spawn

    def drain_transitions(self) -> list[Any]:
        """Pop the transition events accumulated during the most-recent
        tick (or any unconsumed earlier ticks). Consumer calls this
        after each `BLEScanUpdate` to pull `BLEDeviceSeenEvent` /
        `BLEDeviceLeftEvent` for routing to the EventRing + JSONL
        log. Returning a list (not an iterator) makes the contract
        explicit: each call empties the queue."""
        out = list(self._pending_transitions)
        self._pending_transitions.clear()
        return out

    async def events(self) -> AsyncIterator[BLEScanUpdate]:
        loop = asyncio.get_running_loop()
        self._tasks = [
            loop.create_task(self._reader_loop(), name="ble-reader"),
            loop.create_task(self._snapshot_loop(), name="ble-snapshot"),
        ]
        try:
            while True:
                yield await self._queue.get()
        finally:
            self.stop()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            proc = self._proc
            if proc is not None and getattr(proc, "returncode", None) is None:
                wait_fn = getattr(proc, "wait", None)
                if callable(wait_fn):
                    try:
                        await asyncio.wait_for(wait_fn(), timeout=0.5)
                    except asyncio.TimeoutError:
                        try:
                            proc.kill()
                        except (ProcessLookupError, OSError, AttributeError):
                            pass
                        try:
                            await asyncio.wait_for(wait_fn(), timeout=0.5)
                        except Exception:
                            pass
                    except Exception:
                        pass

    @property
    def permission_state(self) -> str:
        """Latest helper BLE permission/reachability state."""
        return self._permission_state

    def stop(self) -> None:
        self._stopped = True
        for t in self._tasks:
            t.cancel()
        proc = self._proc
        if proc is not None and getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
            except (ProcessLookupError, OSError):
                pass

    def _ensure_tables(self) -> None:
        if self._vendors is None:
            self._vendors = load_vendors()
        if self._ouis is None:
            ma_l, ma_m, ma_s = load_ouis_layered()
            self._ouis = ma_l
            self._ouis_ma_m = ma_m
            self._ouis_ma_s = ma_s
        if self._member_uuids is None:
            self._member_uuids = load_member_uuids()

    async def _reader_loop(self) -> None:
        if (
            self._vendors is None
            or self._ouis is None
            or self._member_uuids is None
        ):
            await asyncio.to_thread(self._ensure_tables)
        try:
            if self._spawn_override is not None:
                self._proc = await self._spawn_override()
            else:
                from . import _helper

                argv = _helper._helper_argv(self._helper_path, "ble-scan")
                self._proc = await asyncio.create_subprocess_exec(
                    *argv,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
        except (OSError, FileNotFoundError):
            self._permission_state = "unavailable"
            return

        if self._stopped:
            self._terminate_proc()
            return

        stdout = getattr(self._proc, "stdout", None)
        if stdout is None:
            self._terminate_proc()
            return

        try:
            async for raw in stdout:
                if self._stopped:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip()
                if not line:
                    continue
                state = update_from_line(
                    self._devices, line, vendors=self._vendors,
                    connected=self._connected, ouis=self._ouis,
                    ouis_ma_m=self._ouis_ma_m,
                    ouis_ma_s=self._ouis_ma_s,
                    member_uuids=self._member_uuids,
                )
                if state == "permission_denied":
                    self._permission_state = "denied"
                elif state == "error" and self._permission_state == "unknown":
                    self._permission_state = "error"
                elif state is None and self._permission_state in ("unknown", "error"):
                    # A successful parse implies we are getting real
                    # advertisements — flip to granted exactly once.
                    # Connected entries also count: a Mac with all BLE
                    # devices already paired (no fresh ads) would
                    # otherwise stay "unknown" forever.
                    if any(self._devices) or any(self._connected):
                        self._permission_state = "granted"
        except (asyncio.CancelledError, GeneratorExit):
            self._terminate_proc()
            raise
        except Exception:
            # Any unexpected stream error: stop reading. The snapshot
            # loop continues yielding empty snapshots (per spec) until
            # the consumer breaks.
            pass
        finally:
            if self._stopped:
                self._terminate_proc()

        try:
            rc = await self._proc.wait()
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception:
            rc = None
        # The Swift helper exits with documented codes that each carry
        # different meaning, so map every non-success rc to the most
        # specific permission_state the panel can render. Without this
        # the user sees "scanning…" indefinitely whenever the helper
        # actually died — silently masking Bluetooth-off, unsupported
        # hardware, and stale-installed-bundle scenarios.
        if rc == 3:
            self._permission_state = "denied"
        elif rc == 64:
            # 0.4.0-era helper bundles still in /Applications/ from
            # before this release reach the Swift `default:` case for
            # the unknown `ble-scan` subcommand and exit 64. Surface a
            # distinct "incompatible" state so the panel can suggest a
            # rebuild.
            self._permission_state = "incompatible"
        elif rc in (4, 5):
            # 4 = Bluetooth powered off, 5 = unsupported hardware.
            self._permission_state = "error"
        elif rc not in (None, 0):
            # Any other non-zero exit: assume something went wrong and
            # tell the user, rather than letting "granted" or "unknown"
            # linger while the panel is in fact stale.
            if self._permission_state in ("granted", "unknown"):
                self._permission_state = "error"

    def _terminate_proc(self) -> None:
        proc = self._proc
        if proc is not None and getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
            except (ProcessLookupError, OSError):
                pass

    def _assign_to_cluster(self, state: BLEDevice) -> str | None:
        """Return the existing cluster_id ``state`` joins per the
        shared clustering rules, or None if no match exists.
        """
        if not self._enable_cluster_merger:
            return None
        state_static = _ble_static_identity(state)
        if state_static is not None:
            for cid, cluster in self._clusters.items():
                if cluster.anchor_static_id == state_static:
                    return cid
        if state.vendor_id is None and state.name is None:
            return None
        state_disc = None if state.name else _ble_discriminator(state)
        # Mirror merge_for_display(): short 2-byte nearby Find My status beacons
        # carry zero per-device identity and must not collapse unrelated devices.
        if (
            state.name is None
            and state.type == "Find My target"
            and state_disc is None
        ):
            return None
        for cid, cluster in self._clusters.items():
            # Strong path first: identical non-Apple manufacturer payload.
            if _payload_fuses(
                state,
                anchor_vendor_id=cluster.vendor_id,
                anchor_name=cluster.name,
                anchor_mfg_hex=cluster.anchor_mfg_hex,
                active_members=len(cluster.active_members),
            ):
                return cid
            is_personalized = bool(state.name) and not is_ephemeral_token_name(state.name)
            win = (
                max(_RSSI_WINDOW_DB, _PERSONALIZED_NAME_RSSI_WINDOW_DB)
                if is_personalized
                else _RSSI_WINDOW_DB
            )
            if not _fingerprint_matches(
                state,
                anchor_vendor_id=cluster.vendor_id,
                anchor_name=cluster.name,
                anchor_rssi=cluster.anchor_rssi,
                cluster_services=cluster.service_uuids,
                anchor_type=cluster.anchor_type,
                anchor_device_class=cluster.anchor_device_class,
                enforce_unnamed_type_match=True,
                rssi_window_db=win,
            ):
                continue
            if state.name is None:
                if (
                    state_disc is not None
                    and cluster.anchor_discriminator is not None
                    and state_disc != cluster.anchor_discriminator
                ):
                    continue
                if any(
                    (active_dev := self._devices.get(mid)) is not None
                    and _are_concurrently_active(state, active_dev)
                    for mid in cluster.active_members
                ):
                    continue
            return cid
        return None

    def _create_cluster(self, ident: str, dev: BLEDevice) -> str:
        """Create a new cluster anchored on ``ident`` and register the
        reverse-index entry. Returns the new cluster_id."""
        cid = uuid.uuid4().hex
        anchor_rssi = (
            dev.rssi_smooth if dev.rssi_smooth is not None
            else (dev.rssi_dbm if dev.rssi_dbm is not None else -200)
        )
        self._clusters[cid] = _BLECluster(
            cluster_id=cid,
            representative_id=ident,
            vendor_id=dev.vendor_id,
            name=dev.name,
            anchor_rssi=anchor_rssi,
            service_uuids=set(dev.services),
            members={ident},
            active_members={ident},
            first_seen=dev.first_seen,
            last_seen=dev.last_seen,
            anchor_mfg_hex=dev.manufacturer_hex,
            anchor_type=dev.type,
            anchor_device_class=dev.device_class,
            anchor_static_id=_ble_static_identity(dev),
            anchor_discriminator=None if dev.name else _ble_discriminator(dev),
            anchor_vendor=dev.vendor,
            anchor_service_data_id=service_data_identity(dev.service_data),
        )
        self._identifier_to_cluster[ident] = cid
        return cid

    def _detect_transitions(self, now: datetime) -> None:
        """Compute BLE seen / left transitions for this tick.

        Pure sync helper extracted from `_snapshot_loop` so unit tests
        can exercise the transition logic by populating `_devices`
        directly and calling this method, without spinning up the
        full async events() pipeline.

        Side effects: appends transition events to
        `_pending_transitions`, expires stale entries from
        `_devices` (via `expire_devices`), updates `_seen_identifiers`
        with graduated observations, and threads new anonymous
        identifiers through `_pending_seen` until the presence-gate
        elapses (or until they vanish, in which case they're dropped
        silently — no seen, no left).

        Identifiers already in `_seen_identifiers` or
        `_departed_identifiers` are not re-evaluated.
        """
        # Anchor the launch window on the first tick's clock so
        # synthetic-clock tests are deterministic. Advertising-device
        # seens fired within `_LAUNCH_WARMUP_S` of it are the startup
        # census; tag them so the events modal can fold them.
        if self._started_at is None:
            self._started_at = now
        at_launch = (now - self._started_at).total_seconds() < _LAUNCH_WARMUP_S
        # Expire long-departed identifiers after 10 minutes so static-UUID
        # peripherals returning hours later in 24x7 runs emit fresh seen/left
        # transitions while short edge-of-range flaps stay suppressed.
        # For an identifier already back in `_devices`, only expire it if its
        # current `first_seen` is at least 600 s after `left_at` — otherwise a
        # device that flapped back during the cooldown and stayed would emit a
        # back-dated `BLEDeviceSeenEvent` ~10 minutes later.
        if self._departed_identifiers:
            expired_dep: list[str] = []
            for ident, left_at in self._departed_identifiers.items():
                if left_at is None:
                    continue
                active = self._devices.get(ident)
                if active is not None:
                    if (
                        active.first_seen is not None
                        and (active.first_seen - left_at).total_seconds() >= 600.0
                    ):
                        expired_dep.append(ident)
                elif (now - left_at).total_seconds() >= 600.0:
                    expired_dep.append(ident)
            for ident in expired_dep:
                self._departed_identifiers.pop(ident, None)
                self._seen_identifiers.pop(ident, None)
        # Refresh active cluster anchors so moving devices or delayed SCAN_RSP
        # names keep cluster metadata up to date for future rotations.
        for ident, dev in self._devices.items():
            cid = self._identifier_to_cluster.get(ident)
            if cid is not None and cid in self._clusters:
                cl = self._clusters[cid]
                rssi_now = (
                    dev.rssi_smooth if dev.rssi_smooth is not None
                    else dev.rssi_dbm
                )
                if rssi_now is not None:
                    cl.anchor_rssi = int(round(0.4 * rssi_now + 0.6 * cl.anchor_rssi))
                if dev.name and not cl.name:
                    cl.name = dev.name
                cl.service_uuids |= set(dev.services)
                if dev.first_seen and dev.first_seen < cl.first_seen:
                    cl.first_seen = dev.first_seen
                if dev.last_seen and (cl.last_seen is None or dev.last_seen > cl.last_seen):
                    cl.last_seen = dev.last_seen

        # Advertising-path graduation. Walk BEFORE the expire pass so
        # an identifier that graduates on this tick can still fire its
        # left event if TTL evicts it in the same tick (sub-snapshot
        # race; preserves the seen-then-left ordering invariant).
        new_adv_seens: list[BLEDeviceSeenEvent] = []
        for ident in list(self._devices.keys()):
            if ident in self._seen_identifiers:
                continue
            if ident in self._departed_identifiers:
                continue
            dev = self._devices[ident]
            # Bypass conditions: named device, OR gate disabled.
            # Named adverts are almost always real devices with
            # stable identity (Magic Keyboard, Z-GM0YXG5J, etc.) —
            # waiting on them would make the events log lag the BLE
            # list. Anonymous adverts (vendor + RSSI only) are the
            # noise source we're gating.
            bypass = dev.name is not None or self._presence_gate_s <= 0
            first_seen_at = self._pending_seen.get(ident)
            if first_seen_at is None:
                first_seen_at = now
                if not bypass:
                    self._pending_seen[ident] = first_seen_at
            # Require actual sustained observation span (last_seen - first_seen)
            # >= presence_gate_s so a single-packet ghost sitting idle inside
            # the 30 s TTL never graduates to emit `seen` + `left (seen_for=0s)`.
            observed_span_s = (
                (dev.last_seen - dev.first_seen).total_seconds()
                if dev.last_seen and dev.first_seen
                else 0.0
            )
            graduates = bypass or (observed_span_s >= self._presence_gate_s)
            if not graduates:
                continue
            # v1.8.0 cluster merger: when an identifier graduates,
            # check if it matches an existing cluster's fingerprint.
            # If yes, silently join (the cluster's existing seen
            # already covered this physical device). If no, create
            # a fresh cluster and emit seen for the cluster.
            cid = self._assign_to_cluster(dev)
            if cid is not None:
                cluster = self._clusters[cid]
                cluster.members.add(ident)
                cluster.active_members.add(ident)
                if dev.first_seen and dev.first_seen < cluster.first_seen:
                    cluster.first_seen = dev.first_seen
                if dev.last_seen and (
                    cluster.last_seen is None or dev.last_seen > cluster.last_seen
                ):
                    cluster.last_seen = dev.last_seen
                # Union new services into the cluster's set so future
                # rotations with broader/narrower service lists still
                # match the Jaccard threshold.
                cluster.service_uuids |= set(dev.services)
                self._identifier_to_cluster[ident] = cid
                self._seen_identifiers[ident] = None
                self._pending_seen.pop(ident, None)
                continue
            # Fresh cluster: emit seen with the device's own first_seen
            # timestamp, NOT the graduation wall-clock — the JSONL log
            # should answer "when did the device appear", not "when
            # did the poller become confident".
            self._create_cluster(ident, dev)
            ts = dev.first_seen or first_seen_at
            new_adv_seens.append(BLEDeviceSeenEvent(
                timestamp=ts,
                identifier=ident,
                name=dev.name,
                vendor=dev.vendor,
                rssi_dbm=dev.rssi_dbm,
                service_categories=_ble_service_categories(dev),
                device_type=dev.type,
                device_class=dev.device_class,
                at_launch=at_launch,
                vendor_id=dev.vendor_id,
                manufacturer_hex=dev.manufacturer_hex,
                service_data_id=service_data_identity(dev.service_data),
            ))
            self._seen_identifiers[ident] = None
            self._pending_seen.pop(ident, None)
        if new_adv_seens:
            new_adv_seens.sort(key=lambda ev: ev.timestamp)
            self._pending_transitions.extend(new_adv_seens)
        # Connected peripherals always bypass the gate — they're
        # bonded by definition. Emit `seen` on connect and `left` on
        # disconnect, clearing `_seen_identifiers` on disconnect so a
        # subsequent reconnect fires a fresh `seen`.
        for ident in list(self._connected.keys()):
            dev = self._connected[ident]
            if ident not in self._seen_identifiers:
                self._pending_transitions.append(BLEDeviceSeenEvent(
                    timestamp=now,
                    identifier=ident,
                    name=dev.name,
                    vendor=dev.vendor,
                    rssi_dbm=dev.rssi_dbm,
                    service_categories=_ble_service_categories(dev),
                    device_type=dev.type,
                    device_class=dev.device_class,
                    at_launch=False,
                    vendor_id=dev.vendor_id,
                    manufacturer_hex=dev.manufacturer_hex,
                    service_data_id=service_data_identity(dev.service_data),
                ))
                self._seen_identifiers[ident] = None
            self._connected_active[ident] = dev
        for ident in list(self._connected_active.keys()):
            if ident in self._connected:
                continue
            dev = self._connected_active.pop(ident)
            self._seen_identifiers.pop(ident, None)
            seen_for = (
                max(0.0, (now - dev.first_seen).total_seconds())
                if dev.first_seen
                else 0.0
            )
            self._pending_transitions.append(BLEDeviceLeftEvent(
                timestamp=now,
                identifier=ident,
                name=dev.name,
                vendor=dev.vendor,
                last_rssi_dbm=dev.rssi_dbm,
                service_categories=_ble_service_categories(dev),
                seen_for_seconds=seen_for,
                device_type=dev.type,
                device_class=dev.device_class,
                vendor_id=dev.vendor_id,
                manufacturer_hex=dev.manufacturer_hex,
                service_data_id=service_data_identity(dev.service_data),
            ))
        # Expire TTL'd advertising entries. Emit left ONLY for
        # identifiers that previously graduated to PRESENT — a
        # PENDING identifier that never made it past the gate
        # leaves silently (no seen, no left).
        before = self._devices
        self._devices = expire_devices(
            self._devices, now=now, ttl_s=self._ttl_s,
        )
        # Drop PENDING entries whose underlying _devices entry has
        # gone away before the gate matured. Silent — no seen event
        # ever fired for these, so no left event either. Done after
        # expire so newly-aged-out entries are caught.
        for ident in list(self._pending_seen):
            if ident not in self._devices:
                self._pending_seen.pop(ident)
        for ident, dev in before.items():
            if ident in self._devices:
                continue
            if ident not in self._seen_identifiers:
                # Never graduated to PRESENT (still in PENDING or
                # silently dropped). No paired seen exists, so no
                # left either.
                continue
            if ident in self._departed_identifiers:
                continue
            # v1.8.0 cluster departure: a TTL-evicting identifier
            # might be one of several members of its cluster. Only
            # fire `left` when the LAST active member of the cluster
            # has evicted; otherwise the physical device is still
            # represented by remaining rotations.
            cid = self._identifier_to_cluster.get(ident)
            if cid is not None:
                cluster = self._clusters[cid]
                cluster.active_members.discard(ident)
                if dev.last_seen and (
                    cluster.last_seen is None or dev.last_seen > cluster.last_seen
                ):
                    cluster.last_seen = dev.last_seen
                self._departed_identifiers[ident] = now
                if cluster.active_members:
                    # Partial departure — silent.
                    continue
                # Full cluster departure: emit left under the
                # cluster's representative identifier, measure
                # seen_for_seconds from the cluster's earliest first_seen
                # to the cluster's latest last_seen (clamped >= 0.0).
                rep_id = cluster.representative_id
                end_ts = cluster.last_seen or dev.last_seen
                seen_for = (
                    max(0.0, (end_ts - cluster.first_seen).total_seconds())
                    if end_ts and cluster.first_seen
                    else 0.0
                )
                self._pending_transitions.append(BLEDeviceLeftEvent(
                    timestamp=now,
                    identifier=rep_id,
                    name=cluster.name or dev.name,
                    vendor=cluster.anchor_vendor or dev.vendor,
                    last_rssi_dbm=dev.rssi_dbm,
                    service_categories=_ble_service_categories(dev),
                    seen_for_seconds=seen_for,
                    device_type=cluster.anchor_type or dev.type,
                    device_class=cluster.anchor_device_class or dev.device_class,
                    # Cluster anchor (not the evicting member) so the
                    # familiarity dwell folds under the seen event's key.
                    vendor_id=cluster.vendor_id,
                    manufacturer_hex=cluster.anchor_mfg_hex,
                    service_data_id=(
                        cluster.anchor_service_data_id
                        or service_data_identity(dev.service_data)
                    ),
                ))
                # Tear down the cluster so a future re-arrival
                # under a fresh identifier creates a NEW cluster
                # (and fires a fresh seen — the device's return
                # is a real event worth surfacing).
                for member in cluster.members:
                    self._identifier_to_cluster.pop(member, None)
                del self._clusters[cid]
                continue
            # No cluster registered (e.g. cluster merger was disabled
            # via env or kwarg). Fall back to per-identifier semantics.
            self._pending_transitions.append(BLEDeviceLeftEvent(
                timestamp=now,
                identifier=ident,
                name=dev.name,
                vendor=dev.vendor,
                last_rssi_dbm=dev.rssi_dbm,
                service_categories=_ble_service_categories(dev),
                seen_for_seconds=(
                    max(0.0, (dev.last_seen - dev.first_seen).total_seconds())
                    if dev.last_seen and dev.first_seen
                    else 0.0
                ),
                device_type=dev.type,
                device_class=dev.device_class,
                vendor_id=dev.vendor_id,
                manufacturer_hex=dev.manufacturer_hex,
                service_data_id=service_data_identity(dev.service_data),
            ))
            self._departed_identifiers[ident] = now
        self._prune_identifier_sets()

    def _prune_identifier_sets(self) -> None:
        """Cap `_seen_identifiers` and `_departed_identifiers` during 24x7
        operation by evicting the oldest inactive identifiers first."""
        cap = self._max_history_ids
        if len(self._seen_identifiers) > cap:
            for ident in list(self._seen_identifiers.keys()):
                if len(self._seen_identifiers) <= cap:
                    break
                if (
                    ident in self._devices
                    or ident in self._connected
                    or ident in self._identifier_to_cluster
                ):
                    continue
                self._seen_identifiers.pop(ident, None)
                self._departed_identifiers.pop(ident, None)
        if len(self._departed_identifiers) > cap:
            for ident in list(self._departed_identifiers.keys()):
                if len(self._departed_identifiers) <= cap:
                    break
                if ident in self._devices or ident in self._connected:
                    continue
                self._departed_identifiers.pop(ident, None)

    async def _snapshot_loop(self) -> None:
        # Always emit at least one snapshot promptly so consumers see
        # the initial "(scanning…)" state without waiting a full
        # interval.
        try:
            while not self._stopped:
                now = datetime.now(timezone.utc)
                self._detect_transitions(now)
                merged = merge_for_display(list(self._devices.values()))
                # Connected entries sort alphabetically by name (per spec
                # layout B); RSSI sort would be meaningless given they
                # have no signal reading. Stable, predictable order.
                connected = sorted(
                    self._connected.values(),
                    key=lambda d: ((d.name or "").lower(), d.identifier),
                )
                # Suppress advertising duplicates whose exact normalized name
                # matches a currently connected peripheral so bonded peripherals
                # (Magic Keyboard, Bose, AirPods) do not appear twice.
                connected_names = {
                    d.name.strip().lower()
                    for d in connected
                    if d.name and d.name.strip()
                }
                if connected_names:
                    merged = [
                        d for d in merged
                        if not (
                            d.name
                            and d.name.strip().lower() in connected_names
                        )
                    ]
                put_bounded(
                    self._queue,
                    BLEScanUpdate(
                        devices=merged,
                        permission_state=self._permission_state,
                        connected=connected,
                    ),
                )
                await asyncio.sleep(self._snapshot_interval_s)
        except asyncio.CancelledError:
            raise
