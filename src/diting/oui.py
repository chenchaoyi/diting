"""Shared IEEE OUI prefix → vendor lookup across Wi-Fi, BLE, Bonjour, and LAN.

Loads the three bundled IEEE registry tiers (MA-L 24-bit, MA-M 28-bit,
MA-S 36-bit) from ``src/diting/data/wifi_ouis*.json`` with an in-process
``(resolved_path, mtime_ns, size)`` LRU cache so hot lookup paths never
re-parse the multi-megabyte JSON tables.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

_OUIS_PATH = Path(__file__).resolve().parent / "data" / "wifi_ouis.json"
_OUIS_MA_M_PATH = (
    Path(__file__).resolve().parent / "data" / "wifi_ouis_ma_m.json"
)
_OUIS_MA_S_PATH = (
    Path(__file__).resolve().parent / "data" / "wifi_ouis_ma_s.json"
)


@functools.lru_cache(maxsize=16)
def _load_oui_cached(
    resolved_path: str, mtime_ns: int, size: int,
) -> dict[str, str]:
    del mtime_ns, size  # cache invalidation keys only
    try:
        data = json.loads(Path(resolved_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(k).lower(): str(v)
        for k, v in data.items()
        if k != "_meta" and isinstance(v, str)
    }


_DEFAULT_CACHE: dict[Path, dict[str, str]] = {}


def load_ouis(path: Path | None = None) -> dict[str, str]:
    """Load the bundled IEEE OUI prefix → vendor-name map.

    Keys are normalised to ``aa:bb:cc`` (lower-case, colon-separated 3
    octets). ``_meta`` is filtered out. Results are cached in-process by
    ``(resolved_path, mtime_ns, size)`` so hot lookup paths never re-parse
    the multi-megabyte JSON file. Bundled default paths additionally hit a
    process-lifetime singleton cache to avoid repeated ``stat()``/``resolve()``
    syscalls on 1 Hz UI ticks. A missing / unreadable file yields an empty
    dict; vendor lookup then falls through to None.
    """
    is_default = path is None or path in (_OUIS_PATH, _OUIS_MA_M_PATH, _OUIS_MA_S_PATH)
    target = _OUIS_PATH if path is None else path
    if is_default:
        cached = _DEFAULT_CACHE.get(target)
        if cached is not None:
            return cached
    try:
        st = target.stat()
    except OSError:
        return {}
    if not target.is_file():
        return {}
    result = _load_oui_cached(str(target.resolve()), st.st_mtime_ns, st.st_size)
    if is_default:
        _DEFAULT_CACHE[target] = result
    return result


def load_ouis_layered(
    *,
    ma_l_path: Path | None = None,
    ma_m_path: Path | None = None,
    ma_s_path: Path | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Load all three IEEE OUI tiers as ``(ma_l, ma_m, ma_s)`` dicts.

    Each tier is loaded independently via ``load_ouis()``; missing
    or unreadable files yield empty dicts for that tier so the
    downstream lookup degrades gracefully through the remaining
    tiers.

    Key shapes:

    - MA-L: ``aa:bb:cc`` (24-bit, 3 colon-separated bytes)
    - MA-M: ``aa:bb:cc:d`` (28-bit, 3 bytes + 1 nibble)
    - MA-S: ``aa:bb:cc:dd:e`` (36-bit, 4 bytes + 1 nibble)
    """
    return (
        load_ouis(ma_l_path or _OUIS_PATH),
        load_ouis(ma_m_path or _OUIS_MA_M_PATH),
        load_ouis(ma_s_path or _OUIS_MA_S_PATH),
    )


def _split_mac_octets(identifier: str) -> list[str] | None:
    """Tokenize a MAC string into 6 zero-padded 2-hex-char octets.

    Handles all of:

    - colon-separated full form: ``38:09:fb:0b:be:60``
    - dash-separated full form: ``38-09-fb-0b-be-60``
    - colon-separated with stripped leading zeros (macOS ``arp -an``
      convention): ``24:f:9b:29:c:56`` → octets ``["24","0f","9b","29","0c","56"]``
    - no-separator: ``3809fb0bbe60``

    Returns ``None`` for inputs that don't parse cleanly. Callers
    rely on this normalisation to key into the IEEE registry, which
    is keyed by full 2-hex-char octets.
    """
    if not identifier:
        return None
    s = identifier.replace("-", ":").lower()
    if ":" in s:
        parts = s.split(":")
        if len(parts) != 6:
            return None
        out: list[str] = []
        for p in parts:
            if not p or len(p) > 2:
                return None
            if any(c not in "0123456789abcdef" for c in p):
                return None
            out.append(p.zfill(2))
        return out
    if len(s) != 12 or any(c not in "0123456789abcdef" for c in s):
        return None
    return [s[i : i + 2] for i in range(0, 12, 2)]


def lookup_oui_vendor(
    identifier: str | None,
    ouis: dict[str, str] | None = None,
    *,
    ma_l: dict[str, str] | None = None,
    ma_m: dict[str, str] | None = None,
    ma_s: dict[str, str] | None = None,
) -> str | None:
    """Resolve a BT / LAN / Wi-Fi MAC to a vendor name via the IEEE registry.

    Two calling conventions are supported:

    - **Legacy single-tier**: ``lookup_oui_vendor(mac, ouis)`` — treats
      ``ouis`` as the MA-L (24-bit) map. Preserved so existing call
      sites and tests keep working.
    - **Layered**: ``lookup_oui_vendor(mac, ma_l=…, ma_m=…, ma_s=…)``
      tries the longest prefix first (36 → 28 → 24 bits). First
      match wins. Missing / empty dicts are skipped silently.

    Tolerant of all common MAC separators (``:``, ``-``, none) AND
    of stripped leading zeros per octet (macOS ``arp -an`` displays
    `00:19` as `0:19`, `0f:9b` as `f:9b`, etc.). The tokenizer pads
    every octet to 2 hex chars before keying.
    """
    octets = _split_mac_octets(identifier) if identifier else None
    if octets is None:
        return None

    if ouis is not None and ma_l is None and ma_m is None and ma_s is None:
        prefix = f"{octets[0]}:{octets[1]}:{octets[2]}"
        return ouis.get(prefix)

    resolved_ma_l = ma_l if ma_l is not None else (ouis if ouis is not None else {})
    resolved_ma_m = ma_m if ma_m is not None else {}
    resolved_ma_s = ma_s if ma_s is not None else {}

    ma_l_key = f"{octets[0]}:{octets[1]}:{octets[2]}"
    if resolved_ma_s:
        key_36 = f"{ma_l_key}:{octets[3]}:{octets[4][0]}"
        hit = resolved_ma_s.get(key_36)
        if hit:
            return hit
    if resolved_ma_m:
        key_28 = f"{ma_l_key}:{octets[3][0]}"
        hit = resolved_ma_m.get(key_28)
        if hit:
            return hit
    return resolved_ma_l.get(ma_l_key)
