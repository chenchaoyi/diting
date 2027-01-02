"""Human-readable one-line summary for a push notification.

Simplified scheme (per product call): the doorbell carries the actual
event detail in cleartext so the phone notification is useful at a glance,
rather than a content-free "new activity". The event detail here is the
same low-sensitivity data the app already shows; the full event still
rides the E2E-encrypted envelope for the timeline / report. Localised via
``t()`` so the push follows the desktop's language.
"""

from __future__ import annotations

import re
from typing import Any

from .._watchdog import (
    clean_vendor_name,
    friendly_lan_device_name,
    friendly_target_label,
)
from ..i18n import t

_MAC_OR_BSSID_RE = re.compile(r"^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.IGNORECASE)
_BONJOUR_HEX_PREFIX_RE = re.compile(r"^[0-9A-Fa-f]{6,}@")


def _label(*candidates: Any) -> str:
    for c in candidates:
        if isinstance(c, str) and c.strip():
            return c.strip()
        if c and not isinstance(c, str):
            return str(c)
    return "?"


def _infer_target_role(p: dict[str, Any]) -> str:
    raw = str(p.get("target") or "").strip()
    if raw:
        return friendly_target_label(raw)
    ip = str(p.get("target_ip") or "").strip()
    if ip.startswith(("192.168.", "10.")) or re.match(r"^172\.(?:1[6-9]|2\d|3[01])\.", ip):
        return friendly_target_label("router")
    return friendly_target_label("wan")


def _clean_bonjour_label(p: dict[str, Any]) -> str:
    raw = str(p.get("name") or p.get("category") or "").strip()
    if raw:
        raw = _BONJOUR_HEX_PREFIX_RE.sub("", raw)
        if "._" in raw:
            raw = raw.split("._", 1)[0]
        if raw.strip():
            return raw.strip()
    cat = str(p.get("category") or "").strip()
    return cat or t("Local network service")


def _clean_ble_label(p: dict[str, Any]) -> str:
    for key in ("name", "device_type"):
        val = str(p.get(key) or "").strip()
        if val:
            return val
    vendor = clean_vendor_name(p.get("vendor"))
    cls_val = str(p.get("device_class") or "").strip()
    if vendor and cls_val:
        return f"{vendor} {cls_val}"
    if vendor:
        return vendor
    return t("Unidentified Bluetooth device")


def push_summary(payload: dict[str, Any]) -> str:
    """A short plain-language notification body for one wire event (zero raw IPs/MACs)."""
    etype = payload.get("type")
    p = payload
    if etype == "ble_device_seen":
        return t("BLE nearby: {name}", name=_clean_ble_label(p))
    if etype == "bonjour_service_seen":
        return t("New service: {name}", name=_clean_bonjour_label(p))
    if etype == "lan_host_seen":
        return t("New on Wi-Fi: {name}", name=friendly_lan_device_name(p))
    if etype == "lan_host_dhcp_rotation":
        return t("Wi-Fi address refreshed for {name}", name=friendly_lan_device_name(p))
    if etype == "roam":
        ssid = str(p.get("new_ssid") or p.get("ssid") or "").strip()
        if ssid:
            return t("Switched Wi-Fi access point on {ssid}", ssid=ssid)
        return t("Switched Wi-Fi access point")
    if etype == "link_state":
        if p.get("state") == "associated":
            ssid = str(p.get("ssid") or "").strip()
            return t("Connected: {ssid}", ssid=ssid or t("Current Wi-Fi"))
        return t("Disconnected")
    if etype == "latency_spike":
        return t(
            "Latency spike on {target}: {ms} ms",
            target=_infer_target_role(p),
            ms=_label(p.get("rtt_ms")),
        )
    if etype == "loss_burst":
        return t(
            "Packet loss on {target}: {pct}%",
            target=_infer_target_role(p),
            pct=_label(p.get("loss_pct")),
        )
    if etype == "rf_stir":
        raw_loc = str(p.get("location") or "").strip()
        loc = (
            t("Current Wi-Fi")
            if (not raw_loc or _MAC_OR_BSSID_RE.match(raw_loc))
            else raw_loc
        )
        return t("Wireless signal change near {loc}", loc=loc)
    if etype == "network_change":
        new_ssid = str(p.get("new_ssid") or "").strip()
        if new_ssid:
            return t("Switched Wi-Fi network to {ssid}", ssid=new_ssid)
        return t("Wi-Fi network changed")
    if etype == "insight":
        from ..insights import format_insight_summary

        return format_insight_summary(str(p.get("code", "")), p.get("detail"))
    return str(etype)
