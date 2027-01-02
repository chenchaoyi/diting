"""Privacy anonymizer and canonical event scrubbing table."""

from __future__ import annotations

import ipaddress
import re
from typing import Any

# ---------- LLM bridge (Track B): Anonymizer + Markdown renderer + prompt ----------

_RFC1918_PREFIXES = ("10.", "192.168.")
_RFC1918_172 = tuple(f"172.{n}." for n in range(16, 32))
_IPV4_SENSITIVE_NETS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("100.64.0.0/10"),  # RFC 6598 CGNAT / Tailscale
    ipaddress.IPv4Network("169.254.0.0/16"),  # link-local
)
_PUBLIC_DNS_IPV6_NETS = (
    ipaddress.IPv6Network("2606:4700:4700::/48"),  # Cloudflare DNS
    ipaddress.IPv6Network("2001:4860:4860::/48"),  # Google DNS
    ipaddress.IPv6Network("2620:fe::/48"),         # Quad9
    ipaddress.IPv6Network("2400:3200::/32"),       # AliDNS
)

_MAC_IN_TEXT_RE = re.compile(
    r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])"
)
_IPV4_IN_TEXT_RE = re.compile(
    r"(?<![0-9.])(?:\d{1,3}\.){3}\d{1,3}(?![0-9])(?!\.[0-9])"
)
_IPV6_IN_TEXT_RE = re.compile(
    r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}"
    r"(?:%[A-Za-z0-9_.-]+)?(?![0-9A-Fa-f:])"
)


def _is_rfc1918(ip: str) -> bool:
    """True iff `ip` is in a private RFC1918 range (LAN address)."""
    if not isinstance(ip, str):
        return False
    if ip.startswith(_RFC1918_PREFIXES):
        return True
    if ip.startswith(_RFC1918_172):
        return True
    return False


def _is_sensitive_ip(ip: str) -> bool:
    """True iff `ip` should be redacted by `--anonymize`.

    Covers RFC 1918, CGNAT (100.64.0.0/10), IPv4 link-local (169.254.0.0/16),
    and identifying IPv6 addresses (link-local, ULA, ISP-delegated global
    unicast, IPv4-mapped sensitive addresses). Well-known public DNS
    addresses (1.1.1.1, 8.8.8.8, 114.114.114.114, 2606:4700:4700::1111, …)
    and loopback/unspecified pass through verbatim.
    """
    if not isinstance(ip, str) or not ip:
        return False
    raw = ip.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return _is_rfc1918(ip)
    if isinstance(addr, ipaddress.IPv4Address):
        return any(addr in net for net in _IPV4_SENSITIVE_NETS)
    if addr.ipv4_mapped is not None:
        return any(addr.ipv4_mapped in net for net in _IPV4_SENSITIVE_NETS)
    if addr.is_loopback or addr.is_unspecified:
        return False
    if any(addr in net for net in _PUBLIC_DNS_IPV6_NETS):
        return False
    return True


class Anonymizer:
    """Assigns stable first-seen handles to privacy-sensitive identifiers.

    Same value → same handle across the entire report. Different
    kinds use different prefixes so handles can't accidentally
    collide (`SSID_1` is a different namespace from `AP_1`).

    Handles are deterministic given fixed event ordering — a
    re-run on the same input produces the same handles, which
    lets the user store the mapping for cross-reference.

    Vendor names, service categories, event-type names, magnitudes,
    timestamps, and aggregation counts are NOT anonymized — they
    flow through callers verbatim.
    """

    _PREFIXES = {
        "ssid": "SSID",
        "bssid": "AP",
        "ip": "IP",
        "host": "HOST",
        "ble": "BLE",
        "mac": "MAC",
        "location": "LOC",
        # `name` is only used when scrubbing a raw event log (--raw
        # --anonymize): BLE / device advertised names can be PII
        # ("ccy's iPhone"). The aggregated report never surfaces raw
        # names, so this prefix stays unused there.
        "name": "NAME",
    }

    _SCRUB_KINDS = frozenset(("ssid", "host", "location", "name", "ble"))

    def __init__(self) -> None:
        self._maps: dict[str, dict[str, str]] = {k: {} for k in self._PREFIXES}
        self._counters: dict[str, int] = {k: 0 for k in self._PREFIXES}
        self._scrub_rx: re.Pattern[str] | None = None
        self._scrub_lookup: dict[str, str] = {}
        self._scrub_dirty: bool = False

    def _format_handle(self, kind: str, index: int, original: str) -> str:
        return f"{self._PREFIXES[kind]}_{index}"

    def map(self, kind: str, value: str | None) -> str | None:
        """Return the stable handle for `value` of the given `kind`.

        `None` returns `None`. Empty string returns empty string.
        IP `kind` skips public DNS/non-sensitive IPs (returns them
        unchanged) so `8.8.8.8` / `1.1.1.1` survive verbatim in the report.
        """
        if value is None or value == "":
            return value
        if not isinstance(value, str):
            return None
        if kind == "ip" and not _is_sensitive_ip(value):
            return value
        if kind not in self._maps:
            return value
        bucket = self._maps[kind]
        if value in bucket:
            return bucket[value]
        self._counters[kind] += 1
        handle = self._format_handle(kind, self._counters[kind], value)
        bucket[value] = handle
        if kind in self._SCRUB_KINDS:
            self._scrub_dirty = True
        return handle

    def scrub_text(self, text: str) -> str:
        """Redact sensitive identifiers embedded inside free-form prose
        (e.g. heuristic insight titles/details/TODOs)."""
        if not text:
            return text

        def _repl_mac(m: re.Match[str]) -> str:
            tok = m.group(0)
            low = tok.lower()
            if low in self._maps["bssid"]:
                return self._maps["bssid"][low]
            if tok in self._maps["bssid"]:
                return self._maps["bssid"][tok]
            if low in self._maps["mac"]:
                return self._maps["mac"][low]
            if tok in self._maps["mac"]:
                return self._maps["mac"][tok]
            return self.map("bssid", low) or tok

        def _repl_ipv4(m: re.Match[str]) -> str:
            tok = m.group(0)
            return self.map("ip", tok) or tok

        def _repl_ipv6(m: re.Match[str]) -> str:
            tok = m.group(0)
            if ":" not in tok:
                return tok
            raw = tok.split("%", 1)[0]
            try:
                ipaddress.IPv6Address(raw)
            except ValueError:
                return tok
            return self.map("ip", tok) or tok

        out = _MAC_IN_TEXT_RE.sub(_repl_mac, text)
        out = _IPV4_IN_TEXT_RE.sub(_repl_ipv4, out)
        out = _IPV6_IN_TEXT_RE.sub(_repl_ipv6, out)

        # Also redact any previously mapped non-IP/MAC strings (SSIDs,
        # hostnames, room locations, device names, BLE ids), longest first,
        # using a cached alternation regex rebuilt only when new handles land.
        if self._scrub_dirty:
            pairs: list[tuple[str, str]] = []
            for kind in ("ssid", "host", "location", "name", "ble"):
                for orig, handle in self._maps[kind].items():
                    if orig:
                        pairs.append((orig, handle))
            pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
            lookup: dict[str, str] = {}
            parts: list[str] = []
            for orig, handle in pairs:
                if orig in lookup:
                    continue
                lookup[orig] = handle
                escaped = re.escape(orig)
                if len(orig) <= 3 and orig.isascii() and orig.isalnum():
                    parts.append(rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])")
                else:
                    parts.append(escaped)
            self._scrub_lookup = lookup
            self._scrub_rx = re.compile("|".join(parts)) if parts else None
            self._scrub_dirty = False
        if self._scrub_rx is not None:
            lookup = self._scrub_lookup
            out = self._scrub_rx.sub(lambda m: lookup[m.group(0)], out)
        return out

    def mapping(self) -> list[tuple[str, str]]:
        """Flat ordered list of `(handle, original)` pairs for the
        terminal printout. Order: handles by kind (SSID first, then
        AP, IP, HOST, BLE, MAC), within each kind by first-seen
        index (1, 2, 3, ...)."""
        out: list[tuple[str, str]] = []
        for kind in self._PREFIXES:
            for original, handle in self._maps[kind].items():
                out.append((handle, original))
        # Stable sort by (prefix, numeric-index).
        def _key(pair: tuple[str, str]) -> tuple[str, int]:
            handle, _ = pair
            prefix, _, idx = handle.partition("_")
            try:
                return (prefix, int(idx))
            except ValueError:
                return (prefix, 0)
        out.sort(key=_key)
        return out


# Every event field that can carry PII, grouped by Anonymizer `kind`.
# Single source of truth shared by `--raw --anonymize` and
# `scripts/scrub_capture.py`. `vendor` / `category` / magnitudes /
# timestamps / event-type names pass through (not identifying).
_SCRUB_FIELDS: dict[str, tuple[str, ...]] = {
    "ssid": ("ssid", "previous_ssid", "new_ssid"),
    "bssid": ("bssid", "previous_bssid", "new_bssid"),
    "ip": (
        "ip", "previous_ip", "new_ip", "target_ip",
        "gateway_ip", "router_ip", "new_router_ip", "previous_router_ip",
    ),
    "host": ("host", "hostname", "bonjour_name"),
    "ble": ("identifier", "stable_id", "trust_key", "service_data_id", "manufacturer_hex"),
    "mac": ("mac",),
    "location": ("location", "previous_location", "new_location", "place_name"),
    "name": ("name", "nbns_name", "upnp_friendly_name"),
}

_DETAIL_SAFE_KEYS = frozenset({
    "vendor", "known_vendor", "new_vendor", "previous_vendor",
    "category", "was", "now", "code", "severity", "mode",
    "confidence", "state", "kind", "security",
})


def _scrub_mapping(
    obj: dict[str, Any], anonymizer: "Anonymizer", *, scrub_free_text: bool = False,
) -> dict[str, Any]:
    out = dict(obj)
    mapped_keys: set[str] = set()
    for kind, fields in _SCRUB_FIELDS.items():
        for f in fields:
            mapped_keys.add(f)
            val = out.get(f)
            if isinstance(val, str) and val:
                out[f] = anonymizer.map(kind, val)
    for list_field in ("addresses", "addrs"):
        mapped_keys.add(list_field)
        addrs = out.get(list_field)
        if isinstance(addrs, list):
            out[list_field] = [
                anonymizer.map("ip", a) if isinstance(a, str) else a
                for a in addrs
            ]
    if scrub_free_text:
        for k, v in list(out.items()):
            if k in mapped_keys or k in _DETAIL_SAFE_KEYS:
                continue
            if isinstance(v, str) and v:
                out[k] = anonymizer.scrub_text(v)
            elif isinstance(v, dict):
                out[k] = _scrub_mapping(v, anonymizer, scrub_free_text=True)
            elif isinstance(v, list):
                out[k] = [
                    _scrub_mapping(item, anonymizer, scrub_free_text=True)
                    if isinstance(item, dict)
                    else (anonymizer.scrub_text(item) if isinstance(item, str) and item else item)
                    for item in v
                ]
    return out


def scrub_event(ev: dict[str, Any], anonymizer: "Anonymizer") -> dict[str, Any]:
    """Return a copy of a JSONL event with identifying fields replaced by the
    anonymizer's stable handles. Sensitive IPs (RFC1918, CGNAT, link-local,
    identifying IPv6) are mapped while public DNS IPs, vendor, category,
    magnitudes, and timestamps pass through. Scrubs both `addresses` and
    `addrs` IP lists, `location`, and nested `insight.detail` payloads."""
    out = _scrub_mapping(ev, anonymizer)
    detail = out.get("detail")
    if isinstance(detail, dict):
        out["detail"] = _scrub_mapping(detail, anonymizer, scrub_free_text=True)
    elif isinstance(detail, str) and detail:
        out["detail"] = anonymizer.scrub_text(detail)
    return out

