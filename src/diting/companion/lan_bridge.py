"""Desktop LAN/ARP/OUI snapshot bridge for paired ``diting-mobile`` clients.

iOS and Android restrict direct ARP-table reads, so ``diting-mobile`` sees
IPv4 reachability and Bonjour/SSDP/NBNS probes without MAC addresses or OUI
vendors. When the Mac is paired and on the same subnet, this module builds
a compact, bounded ``lan_snapshot`` payload (max 64 hosts) and throttles
silent encrypted syncs so the phone's LAN view lights up with real MACs,
OUI vendors, and desktop-inferred device classes without firing APNs pushes.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable, Iterable

MAX_SNAPSHOT_HOSTS = 64
DEFAULT_RESYNC_INTERVAL_S = 300.0
DEFAULT_CHANGE_MIN_GAP_S = 30.0


def _host_sort_key(h: Any) -> tuple[int, int, str]:
    rank = 0 if getattr(h, "is_self", False) else (1 if getattr(h, "is_gateway", False) else 2)
    ip = str(getattr(h, "ip", "") or "")
    return (rank, 0, ip)


def build_lan_snapshot_payload(
    hosts: Iterable[Any],
    *,
    subnet: str | None = None,
    gateway_ip: str | None = None,
    ssid: str | None = None,
    familiarity: Any | None = None,
    timestamp: datetime | None = None,
    max_hosts: int = MAX_SNAPSHOT_HOSTS,
) -> dict[str, Any]:
    """Serialize up to ``max_hosts`` ``LANHost`` objects into a wire-valid
    ``lan_snapshot`` payload, prioritizing self and gateway before slicing."""
    ts = (timestamp or datetime.now().astimezone()).astimezone().isoformat()
    compact: list[dict[str, Any]] = []
    for h in sorted(hosts, key=_host_sort_key):
        if len(compact) >= max_hosts:
            break
        ip = getattr(h, "ip", None)
        mac = getattr(h, "mac", None)
        if not ip or not mac:
            continue
        entry: dict[str, Any] = {
            "ip": str(ip),
            "mac": str(mac).lower(),
        }
        vendor = getattr(h, "vendor", None)
        if vendor:
            entry["vendor"] = str(vendor)
        dc = getattr(h, "device_class", None)
        if dc:
            entry["device_class"] = str(dc)
        hostname = getattr(h, "hostname", None)
        if hostname:
            entry["hostname"] = str(hostname)
        bname = getattr(h, "bonjour_name", None)
        if bname:
            entry["bonjour_name"] = str(bname)
        is_gw = bool(getattr(h, "is_gateway", False))
        is_self = bool(getattr(h, "is_self", False))
        if is_gw:
            entry["is_gateway"] = True
        if is_self:
            entry["is_self"] = True
        trust_state: str | None = None
        if familiarity is not None:
            key = f"lan:{entry['mac']}"
            alias_fn = getattr(familiarity, "alias_for", None)
            alias = alias_fn(key) if callable(alias_fn) else None
            if alias:
                entry["alias"] = alias
            trust_fn = getattr(familiarity, "trust_state_for", None)
            trust_state = trust_fn(key) if callable(trust_fn) else None
        if trust_state and trust_state != "unconfirmed":
            entry["trust_state"] = trust_state
        elif is_self or is_gw:
            entry["trust_state"] = "confirmed"
        compact.append(entry)

    payload: dict[str, Any] = {
        "ts": ts,
        "type": "lan_snapshot",
        "subnet": subnet,
        "gateway_ip": gateway_ip,
        "hosts": compact,
    }
    if ssid:
        payload["ssid"] = ssid
    return payload


class LanSnapshotThrottle:
    """Rate-limit and deduplicate silent ``lan_snapshot`` companion publishes."""

    def __init__(
        self,
        *,
        resync_interval_s: float = DEFAULT_RESYNC_INTERVAL_S,
        change_min_gap_s: float = DEFAULT_CHANGE_MIN_GAP_S,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resync_interval = resync_interval_s
        self._change_min_gap = change_min_gap_s
        self._monotonic = monotonic
        self._last_sent_at: float | None = None
        self._last_digest: tuple[Any, ...] | None = None

    @staticmethod
    def _digest(payload: dict[str, Any]) -> tuple[Any, ...]:
        hosts = payload.get("hosts") or ()
        return (
            payload.get("subnet"),
            payload.get("gateway_ip"),
            payload.get("ssid"),
            tuple(
                (
                    h.get("ip"),
                    h.get("mac"),
                    h.get("vendor"),
                    h.get("device_class"),
                    h.get("bonjour_name"),
                    h.get("hostname"),
                    h.get("alias"),
                    h.get("trust_state"),
                )
                for h in hosts
            ),
        )

    def force_next(self) -> None:
        """Bypass resync and min-gap throttling on the next ``maybe_publish`` call."""
        self._last_sent_at = None
        self._last_digest = None

    def maybe_publish(self, sink: Any, payload: dict[str, Any]) -> bool:
        """Offer ``payload`` silently to ``sink`` if changed or resync is due."""
        if sink is None or not payload.get("hosts"):
            return False
        now = self._monotonic()
        digest = self._digest(payload)
        if self._last_sent_at is not None:
            elapsed = now - self._last_sent_at
            if digest == self._last_digest:
                if elapsed < self._resync_interval:
                    return False
            elif elapsed < self._change_min_gap:
                return False
        offer_silent = getattr(sink, "offer_silent", None)
        if not callable(offer_silent):
            return False
        sent = bool(offer_silent(payload))
        if sent:
            self._last_sent_at = now
            self._last_digest = digest
        return sent
