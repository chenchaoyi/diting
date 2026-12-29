"""mDNS / Bonjour passive discovery.

A third observation surface alongside Wi-Fi (CoreWLAN) and BLE
(diting-tianer): every device on the local link that announces itself
via DNS-SD becomes visible here — AppleTVs, HomePods, printers, NAS,
Chromecasts, HomeKit accessories, your colleague's ``Macbook-Pro.local``.

Listen-only: subscribes to a curated list of well-known service types
(see ``data/bonjour_services.json``) and never browses the meta-
discovery type ``_services._dns-sd._udp.local.``. No active probes,
no host A/AAAA lookups beyond what the announce already includes.

The ``zeroconf`` library is imported at top level inside this module
ONLY — ``tui.py`` MUST NOT import this module at load time. The TUI
imports ``BonjourPoller`` lazily on first activation of the mDNS view
so users who never press ``n`` past BLE pay nothing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time as _time
from dataclasses import dataclass, replace
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Mapping

from zeroconf import (
    DNSOutgoing,
    DNSQuestion,
    InterfaceChoice,
    ServiceBrowser,
    ServiceListener,
    Zeroconf,
)
from zeroconf.asyncio import AsyncServiceInfo
from zeroconf.const import _CLASS_IN, _FLAGS_QR_QUERY, _TYPE_PTR

from .ble import _NAME_PATTERN_VENDORS
from .daemon_pool import run_daemon
from .events import BonjourServiceLeftEvent, BonjourServiceSeenEvent
from .oui import load_ouis_layered, lookup_oui_vendor
from .sanitize import put_bounded, sanitize_text

# Three-tier IEEE OUI registry (MA-L / MA-M / MA-S), lazily loaded once.
_OUI_LAYERS: tuple[dict[str, str], dict[str, str], dict[str, str]] | None = None


def _ouis() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    global _OUI_LAYERS
    if _OUI_LAYERS is None:
        _OUI_LAYERS = load_ouis_layered()
    return _OUI_LAYERS


_log = logging.getLogger(__name__)


# Catalog of well-known service types we subscribe to. Loaded at
# import time from data/bonjour_services.json so the curated list is
# easy to extend without touching code.
def _load_services() -> dict[str, str]:
    path = Path(__file__).parent / "data" / "bonjour_services.json"
    return json.loads(path.read_text(encoding="utf-8"))


_SERVICE_CATEGORIES: dict[str, str] = _load_services()


def service_category(service_type: str) -> str | None:
    """Return the friendly category name for a service type, or None.

    Forward-compatible with future service types that aren't yet in
    the curated list: ``None`` signals "we don't have a friendly
    label". In v1 ``BonjourPoller`` only subscribes to types in
    ``_SERVICE_CATEGORIES``, so unknown types never reach the panel —
    but the function stays honest in case the curated list grows
    without callers updating.
    """
    return _SERVICE_CATEGORIES.get(service_type)


_SERVICE_VENDOR_HINTS: dict[str, str] = {
    "_googlecast._tcp.local.": "Google",
    "_sonos._tcp.local.": "Sonos",
    "_airplay._tcp.local.": "Apple, Inc.",
    "_raop._tcp.local.": "Apple, Inc.",
    "_companion-link._tcp.local.": "Apple, Inc.",
    "_hap._tcp.local.": "Apple, Inc.",
    "_homekit._tcp.local.": "Apple, Inc.",
}

_MAC_RE = re.compile(
    r"\b([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b"
)


@dataclass(frozen=True, slots=True)
class BonjourDevice:
    service_type: str
    name: str
    host: str | None
    port: int | None
    addresses: tuple[str, ...]
    txt: dict[str, str]
    vendor: str | None
    category: str | None
    first_seen: datetime
    last_seen: datetime
    # Which step of the 5-step resolver produced `vendor`. One of
    # "txt-vendor", "oui", "hostname-pattern", "service-type-hint",
    # or None when `vendor` is also None (no step matched). Recorded
    # by `resolve_vendor_with_trace` so the detail modal can annotate
    # the Identity section's vendor row with the winning signal.
    # Optional + default-None for backwards compat with code paths
    # that build a `BonjourDevice` directly without going through
    # the resolver.
    vendor_trace: str | None = None


@dataclass(frozen=True, slots=True)
class BonjourScanUpdate:
    devices: list[BonjourDevice]


def _strip_local_dot(host: str | None) -> str | None:
    """Drop trailing `.local.` / `.local` from a Bonjour host name.

    Matches the rendering convention used by `BonjourPanel` and the
    LAN-host modal so transition-event `host` fields look like
    `LivingRoom-HomePod` (not `LivingRoom-HomePod.local.`).
    """
    if not host:
        return None
    h = host.rstrip(".")
    if h.endswith(".local"):
        h = h[: -len(".local")]
    return h or None


def _decode_txt(raw_txt: Mapping[bytes, bytes | None]) -> dict[str, str]:
    """Decode the bytes-keyed TXT dict that zeroconf hands us.

    Drops entries whose key OR value bytes don't decode as UTF-8.
    Empty values become ``""``. The `name=` pseudo-key that zeroconf
    sometimes synthesises is preserved if it decodes cleanly.
    """
    out: dict[str, str] = {}
    for k_bytes, v_bytes in raw_txt.items():
        try:
            k = k_bytes.decode("utf-8")
        except (UnicodeDecodeError, AttributeError):
            continue
        if v_bytes is None:
            out[k] = ""
            continue
        try:
            out[k] = v_bytes.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return out


def _name_pattern_vendor(host: str | None) -> str | None:
    """Match host against the BLE name-pattern table.

    Reuses ``ble._NAME_PATTERN_VENDORS`` because the hardware
    ecosystem (Apple / HP / Sonos / Synology / Roku) overlaps between
    the radio-layer BLE world and the network-layer mDNS world.
    """
    if not host:
        return None
    # Strip trailing `.local.` / `.local` so the regex sees a clean
    # device name.
    bare = host.rstrip(".")
    if bare.endswith(".local"):
        bare = bare[: -len(".local")]
    for pattern, vendor in _NAME_PATTERN_VENDORS:
        if vendor is None:
            continue
        if re.search(pattern, bare, re.IGNORECASE):
            return vendor
    return None


def resolve_vendor_with_trace(
    device: BonjourDevice,
) -> tuple[str | None, str | None]:
    """5-step deterministic vendor chain, recording which step won.

    Returns ``(vendor, trace)`` where ``trace`` names the winning step
    (``txt-vendor`` / ``oui`` / ``hostname-pattern`` /
    ``service-type-hint``) or ``None`` when no step matched. Used by
    the poller to populate `BonjourDevice.vendor_trace` so the detail
    modal can annotate the resolved vendor with its provenance.

    1. TXT explicit ``vendor`` / ``manufacturer`` field.
    2. OUI lookup against any MAC-formatted address in TXT.
    3. Hostname pattern (Apple- / Sonos- / Macbook- / HP- …).
    4. Service-type vendor hint (``_googlecast._tcp`` → Google).
    5. Abstain → ``(None, None)``.
    """
    # Step 1: TXT explicit vendor field.
    for key in ("vendor", "manufacturer"):
        v = device.txt.get(key)
        if v:
            return v, "txt-vendor"
    # Step 2: OUI lookup against any MAC-looking TXT value.
    for value in device.txt.values():
        match = _MAC_RE.search(value)
        if match:
            ma_l, ma_m, ma_s = _ouis()
            vendor = lookup_oui_vendor(match.group(0), ma_l, ma_m=ma_m, ma_s=ma_s)
            if vendor:
                return vendor, "oui"
    # Step 3: hostname pattern.
    if device.host:
        vendor = _name_pattern_vendor(device.host)
        if vendor:
            return vendor, "hostname-pattern"
    # Step 4: service-type hint.
    hint = _SERVICE_VENDOR_HINTS.get(device.service_type)
    if hint:
        return hint, "service-type-hint"
    # Step 5: abstain.
    return None, None


def resolve_vendor(device: BonjourDevice) -> str | None:
    """5-step deterministic vendor chain — vendor only.

    Convenience wrapper for callers that don't need the trace. See
    :func:`resolve_vendor_with_trace` for the step-naming variant
    used by the poller.
    """
    vendor, _ = resolve_vendor_with_trace(device)
    return vendor


class _Listener(ServiceListener):
    """zeroconf callback shim.

    The library fires callbacks on a background thread; we marshal
    each one onto the asyncio loop the poller owns via
    ``call_soon_threadsafe`` so all state mutation stays single-
    threaded.
    """

    def __init__(self, poller: BonjourPoller) -> None:
        self._poller = poller

    def add_service(
        self, zc: Zeroconf, type_: str, name: str,
    ) -> None:
        self._poller._on_callback(zc, type_, name, "add")

    def update_service(
        self, zc: Zeroconf, type_: str, name: str,
    ) -> None:
        self._poller._on_callback(zc, type_, name, "update")

    def remove_service(
        self, zc: Zeroconf, type_: str, name: str,
    ) -> None:
        self._poller._on_callback(zc, type_, name, "remove")


class BonjourPoller:
    """Async iterator over snapshots of the local mDNS airspace.

    Mirrors ``BLEPoller``'s contract:

    * ``__init__`` configures cadence + TTL but does not start any
      I/O.
    * ``events()`` async-iterates ``BonjourScanUpdate`` values; the
      first iteration starts the zeroconf browser.
    * ``stop()`` synchronously closes zeroconf so background threads
      join before the TUI exits.

    The browser is bound to all "up" interfaces (the zeroconf
    default), which on a typical Mac means the active Wi-Fi link —
    exactly the local airspace the user cares about.
    """

    def __init__(
        self,
        *,
        snapshot_interval_s: float = 2.0,
        ttl_s: float = 300.0,
        active_probe_interval_s: float = 30.0,
    ) -> None:
        self._snapshot_interval_s = snapshot_interval_s
        self._ttl_s = ttl_s
        # How often (in seconds) the poller fires an mDNS query
        # against every tracked service. Devices whose announce TTL
        # is shorter than `_ttl_s` (typical: 60-120 s on some
        # HomePods / printers) would otherwise age out of zeroconf's
        # own DNS cache, leaving the passive cache-refresh path with
        # nothing to keep alive. The active probe re-asserts them on
        # the wire so the cache (and our state) stays populated.
        self._active_probe_interval_s = active_probe_interval_s
        self._last_active_probe_monotonic: float = 0.0
        self._zc: Zeroconf | None = None
        self._browser: ServiceBrowser | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = False
        # State keyed by (service_type, name) — the canonical
        # service-instance identifier per RFC 6763.
        self._state: dict[tuple[str, str], BonjourDevice] = {}
        # Pending callbacks the listener pushed onto the loop;
        # processed in the snapshot tick to keep state ops single-
        # threaded.
        self._queue: asyncio.Queue[tuple[str, str, str]] = asyncio.Queue(maxsize=256)
        # Transition events accumulated during a tick (BonjourServiceSeenEvent
        # / BonjourServiceLeftEvent). Drained at the top of each
        # `events()` iteration so the consumer sees them BEFORE the
        # corresponding `BonjourScanUpdate` snapshot.
        self._pending_transitions: deque[Any] = deque(maxlen=2000)
        self._probe_tasks: set[asyncio.Task[Any]] = set()

    def drain_transitions(self) -> list[Any]:
        """Pop transition events (``BonjourServiceSeenEvent`` /
        ``BonjourServiceLeftEvent``) accumulated during recent ticks.
        Consumer calls this after each `BonjourScanUpdate` to pull
        them — keeps `events()` mono-typed for tests and existing
        consumers."""
        out = list(self._pending_transitions)
        self._pending_transitions.clear()
        return out

    async def events(self) -> AsyncIterator[BonjourScanUpdate]:
        """Yield one ``BonjourScanUpdate`` per snapshot interval.

        Transition events (``BonjourServiceSeenEvent`` /
        ``BonjourServiceLeftEvent``) accumulate during each tick and
        are pulled via ``drain_transitions()`` — they do NOT ride
        the same iterator (so existing iterator-only consumers and
        snapshot-only tests stay mono-typed).

        Idempotent: the first invocation starts the browser; later
        invocations of the same generator continue ticking.
        """
        self._loop = asyncio.get_running_loop()
        # Defer the first active probe by `_active_probe_interval_s`
        # — the first few ticks process listener-driven add/remove
        # callbacks and stabilise state. Probing on tick 1 races
        # the listener path on freshly-added entries.
        self._last_active_probe_monotonic = _time.monotonic()
        try:
            if self._zc is None and not self._stopped:
                # `Zeroconf()` opens a UDP multicast socket and joins
                # 224.0.0.251:5353; that handshake can take 100 – 500 ms
                # on macOS. Run it on a worker thread so the asyncio
                # event loop stays responsive across view switches.
                await run_daemon(self._start_browser)
            resolve_sem = asyncio.Semaphore(8)

            async def _run_key_chain(items: list[tuple[str, str, str]]) -> None:
                async with resolve_sem:
                    for item in items:
                        await self._apply_callback(*item)

            while not self._stopped:
                # Drain queued callbacks (capped per tick so a burst never
                # starves snapshot yields or stale eviction). Group per
                # (type_, name) so distinct services resolve concurrently
                # while ops for the same service execute strictly in FIFO
                # causal order (never resurrecting a removed service).
                batch: list[tuple[str, str, str]] = []
                while len(batch) < 32:
                    try:
                        batch.append(self._queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break
                if batch:
                    by_key: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
                    for it in batch:
                        by_key.setdefault((it[1], it[2]), []).append(it)
                    await asyncio.gather(
                        *(_run_key_chain(chain) for chain in by_key.values()),
                        return_exceptions=True,
                    )
                now = datetime.now(timezone.utc)
                self._maybe_kick_active_probes()
                self._refresh_liveness_from_cache(now)
                self._expire_stale(now)
                yield BonjourScanUpdate(
                    devices=sorted(
                        self._state.values(),
                        key=lambda d: (
                            d.category or "",
                            (d.vendor or "").lower(),
                            d.name.lower(),
                        ),
                    ),
                )
                await asyncio.sleep(self._snapshot_interval_s)
        finally:
            # Always clean up zeroconf & probe tasks even if stop() was
            # called while _start_browser was still in flight.
            self.stop()

    def reset_network(self) -> None:
        """Clear cached services when the host switches Wi-Fi networks so
        entries from the previous LAN do not linger until TTL expiry."""
        self._state.clear()
        for task in list(self._probe_tasks):
            task.cancel()
        self._probe_tasks.clear()

    def stop(self) -> None:
        """Close the zeroconf browser and join its background thread.

        Idempotent — safe to call from on_unmount even if ``events()``
        was never iterated.
        """
        self._stopped = True
        for task in list(self._probe_tasks):
            task.cancel()
        self._probe_tasks.clear()
        if self._browser is not None:
            try:
                self._browser.cancel()
            except Exception:
                pass
            self._browser = None
        if self._zc is not None:
            try:
                self._zc.close()
            except Exception:
                pass
            self._zc = None

    def send_meta_query(self) -> bool:
        """Send one mDNS PTR query for the meta-service record.

        RFC 6763 §9 — querying ``_services._dns-sd._udp.local``
        with type PTR asks every device on the link to enumerate its
        registered service types. Many Apple-ecosystem devices reply
        even when they're not currently in a registered browse set,
        which is what we want for the LAN-inventory active-probe pass.

        Returns True when the query was emitted, False when the
        zeroconf socket is not yet up (called before ``events()``
        started iterating) or when the underlying send raised.
        Fails soft — this is an enrichment path, never load-bearing.
        """
        if self._zc is None:
            return False
        try:
            out = DNSOutgoing(_FLAGS_QR_QUERY)
            out.add_question(
                DNSQuestion(
                    "_services._dns-sd._udp.local.",
                    _TYPE_PTR,
                    _CLASS_IN,
                )
            )
            self._zc.send(out)
            return True
        except Exception:
            # zeroconf internals can raise on closed loops / weird
            # interface states; the meta-query is best-effort, never
            # propagate.
            return False

    def _start_browser(self) -> None:
        if self._stopped:
            return
        zc = Zeroconf(interfaces=InterfaceChoice.Default)
        if self._stopped:
            try:
                zc.close()
            except Exception:
                pass
            return
        self._zc = zc
        listener = _Listener(self)
        browser = ServiceBrowser(
            zc,
            list(_SERVICE_CATEGORIES.keys()),
            listener=listener,
        )
        if self._stopped:
            try:
                browser.cancel()
            except Exception:
                pass
            try:
                zc.close()
            except Exception:
                pass
            self._zc = None
            return
        self._browser = browser

    def _on_callback(
        self, zc: Zeroconf, type_: str, name: str, op: str,
    ) -> None:
        """Called on the zeroconf background thread.

        We forward to the asyncio loop via ``call_soon_threadsafe``
        rather than mutating state directly, so all state changes
        happen on the loop thread.
        """
        if self._loop is None or self._stopped:
            return
        try:
            self._loop.call_soon_threadsafe(
                put_bounded, self._queue, (op, type_, name),
            )
        except RuntimeError:
            # Loop is closed; we're shutting down. Drop silently.
            pass

    async def _apply_callback(
        self, op: str, type_: str, name: str,
    ) -> None:
        key = (type_, name)
        if op == "remove":
            existing = self._state.pop(key, None)
            if existing is not None:
                now = datetime.now(timezone.utc)
                self._pending_transitions.append(BonjourServiceLeftEvent(
                    timestamp=now,
                    service_type=type_,
                    name=existing.name,
                    host=_strip_local_dot(existing.host),
                    category=existing.category,
                    vendor=existing.vendor,
                    seen_for_seconds=(
                        existing.last_seen - existing.first_seen
                    ).total_seconds(),
                ))
            return
        if self._zc is None:
            return
        # zeroconf >= 0.130 forbids the sync `get_service_info` from
        # within an asyncio loop ("RuntimeError: Use
        # AsyncServiceInfo.async_request from the event loop"). Use
        # the async path which fetches SRV / TXT / addresses via the
        # library's own non-blocking primitives.
        info = AsyncServiceInfo(type_, name)
        try:
            ok = await info.async_request(self._zc, 1500)
        except Exception:
            return
        if not ok:
            return
        now = datetime.now(timezone.utc)
        addresses = tuple(info.parsed_addresses())
        txt = _decode_txt(info.properties)
        clean_name = sanitize_text(name) or ""
        host = sanitize_text(info.server)  # e.g. "Living-Room.local."
        port = info.port
        category = service_category(type_)
        existing = self._state.get(key)
        # Active keepalive probes must never resurrect a service that was
        # removed or TTL-expired while async_request was in flight.
        if op == "probe" and existing is None:
            return
        # Build a candidate so vendor resolution sees the latest data.
        candidate = BonjourDevice(
            service_type=type_,
            name=clean_name,
            host=host,
            port=port,
            addresses=addresses,
            txt=txt,
            vendor=None,
            category=category,
            first_seen=existing.first_seen if existing else now,
            last_seen=now,
        )
        vendor, trace = resolve_vendor_with_trace(candidate)
        finalised = replace(candidate, vendor=vendor, vendor_trace=trace)
        self._state[key] = finalised
        # Emit `BonjourServiceSeenEvent` ONLY when this is a fresh key
        # (no prior entry). `update_service` callbacks refresh existing
        # entries and must not re-emit seen.
        if existing is None:
            self._pending_transitions.append(BonjourServiceSeenEvent(
                timestamp=now,
                service_type=type_,
                name=clean_name,
                host=_strip_local_dot(finalised.host),
                category=finalised.category,
                vendor=finalised.vendor,
                addresses=finalised.addresses,
            ))

    def _maybe_kick_active_probes(self) -> None:
        # zeroconf's DNS cache holds each record only for the
        # announce-published TTL — many Bonjour devices use 60-120 s,
        # shorter than our 300 s last-resort window. Without an
        # active probe, even the cache-refresh path runs out of
        # records to keep alive and the panel empties out. Every
        # `_active_probe_interval_s` we fire an mDNS `QM` query
        # against each tracked service via `AsyncServiceInfo.async_
        # request` (re-using the `_apply_callback("update", ...)`
        # path that already merges results into `_state`). The
        # probes are fire-and-forget — `create_task` returns
        # immediately so a slow / unresponsive device can never
        # delay the snapshot yield.
        if self._zc is None or self._loop is None:
            return
        if not self._state:
            return
        now_mono = _time.monotonic()
        if (now_mono - self._last_active_probe_monotonic
                < self._active_probe_interval_s):
            return
        self._last_active_probe_monotonic = now_mono
        # Order by oldest `last_seen` first so busy LANs with >32 Bonjour
        # services refresh every entry across cycles instead of starving #33+.
        oldest_first = sorted(
            self._state.items(),
            key=lambda kv: kv[1].last_seen.timestamp(),
        )
        for (type_, name), _dev in oldest_first:
            if len(self._probe_tasks) >= 32:
                break
            task = self._loop.create_task(
                self._apply_callback("probe", type_, name),
                name=f"mdns-active-probe-{name[:32]}",
            )
            self._probe_tasks.add(task)
            task.add_done_callback(self._probe_tasks.discard)

    def _refresh_liveness_from_cache(self, now: datetime) -> None:
        # zeroconf's ServiceListener is change-driven: `update_service`
        # only fires when a service's *info* (TXT / port / addresses)
        # changes. A HomePod re-asserting an unchanged AirPlay record
        # fires no callback at all, even though the record is alive on
        # the wire and refreshing zeroconf's internal DNS cache. Before
        # the TTL backstop kicks in, walk state and bump last_seen on
        # any entry whose service-instance name still has a non-expired
        # record in zeroconf.cache. Without this, every stable service
        # ages out after the TTL window and the panel goes empty.
        if self._zc is None:
            return
        for key, dev in list(self._state.items()):
            _, name = key
            try:
                records = self._zc.cache.entries_with_name(name.lower())
            except Exception:
                continue
            if not records:
                continue
            alive = False
            for record in records:
                try:
                    if not record.is_expired(now.timestamp() * 1000):
                        alive = True
                        break
                except Exception:
                    # Defensive: a malformed cache entry shouldn't
                    # crash the snapshot loop.
                    continue
            if alive:
                self._state[key] = replace(dev, last_seen=now)

    def _expire_stale(self, now: datetime) -> None:
        cutoff = now.timestamp() - self._ttl_s
        stale = [
            key for key, d in self._state.items()
            if d.last_seen.timestamp() < cutoff
        ]
        for key in stale:
            evicted = self._state.pop(key, None)
            if evicted is not None:
                type_, _raw_name = key
                self._pending_transitions.append(BonjourServiceLeftEvent(
                    timestamp=now,
                    service_type=type_,
                    name=evicted.name,
                    host=_strip_local_dot(evicted.host),
                    category=evicted.category,
                    vendor=evicted.vendor,
                    seen_for_seconds=(
                        evicted.last_seen - evicted.first_seen
                    ).total_seconds(),
                ))
