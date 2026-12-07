"""Async WiFi polling layer.

Drives the backend on a fixed cadence and emits a typed event stream
consumers (CLI, TUI) iterate over without caring about asyncio internals.

Cadences:
- connection: 1 Hz (cheap, sub-millisecond CoreWLAN call)
- scan: 0.2 Hz, run in a thread executor since macOS scan blocks ~3s

Roaming detection lives here, not in the UI: a roam is a property of
the data stream, not a rendering concern.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

from .backend import WiFiBackend
from .daemon_pool import run_daemon
from .models import Connection, ScanResult
from .sanitize import put_bounded


@dataclass(frozen=True, slots=True)
class ConnectionUpdate:
    """One snapshot of the local association. None means unassociated."""
    connection: Connection | None


@dataclass(frozen=True, slots=True)
class ScanUpdate:
    """One full pass of nearby APs."""
    results: list[ScanResult]


@dataclass(frozen=True, slots=True)
class RoamEvent:
    """Two consecutive non-None BSSIDs differed.

    Carries the channel for each side so renderers can label band
    switches (same physical AP, different radio) without re-querying
    the inventory.

    `previous_ssid` / `new_ssid` are the SSID associated with each
    side at the moment the roam was observed. Default-None for
    backwards compat with code paths that construct the event
    without going through the poller; the poller always fills them
    when it has them.
    """
    timestamp: datetime
    previous_bssid: str
    previous_channel: int | None
    new_bssid: str
    new_channel: int | None
    previous_ssid: str | None = None
    new_ssid: str | None = None
    # Familiarity of the AP roamed TO (ap:<new_bssid>), stamped by the
    # EventLogger when a store is wired; serialised None-omitted.
    familiarity: str | None = None
    # Security mode of the new AP after the roam (enables downgrade detection).
    security: str | None = None


Event = ConnectionUpdate | ScanUpdate | RoamEvent


class WiFiPoller:
    """Background polling driver.

    Single-use: call `events()` once and iterate it. On generator close
    (consumer breaks out, or the surrounding asyncio task is cancelled)
    the internal polling tasks are cancelled and awaited.
    """

    def __init__(
        self,
        backend: WiFiBackend,
        *,
        connection_interval: float = 1.0,
        scan_interval: float = 7.0,
    ) -> None:
        self._backend = backend
        self._connection_interval = connection_interval
        # CoreWLAN's scan throttle empirically sits around 5 s — pinning
        # the interval to exactly 5 s catches the throttle window every
        # other call and the backend returns []. 7 s gives ~2 s of grace
        # and produces consistent non-empty results in practice.
        self._scan_interval = max(scan_interval, 3.0)
        self._queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=256)
        self._last_bssid: str | None = None
        self._last_channel: int | None = None
        self._last_ssid: str | None = None
        # Set externally to wake the scan loop early (UI 'r' key).
        self._scan_wakeup: asyncio.Event | None = None

    async def events(self) -> AsyncIterator[Event]:
        loop = asyncio.get_running_loop()
        tasks = [
            loop.create_task(self._connection_loop(), name="poller-conn"),
            loop.create_task(self._scan_loop(), name="poller-scan"),
        ]
        try:
            while True:
                yield await self._queue.get()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _connection_loop(self) -> None:
        while True:
            try:
                conn = await run_daemon(self._backend.get_connection)
            except Exception:
                conn = None
            put_bounded(self._queue, ConnectionUpdate(conn))
            self._maybe_emit_roam(conn)
            await asyncio.sleep(self._connection_interval)

    async def _scan_loop(self) -> None:
        # Lazy-init the wakeup event in the loop that owns it.
        self._scan_wakeup = asyncio.Event()
        while True:
            try:
                results = await run_daemon(self._backend.scan)
            except Exception:
                results = []
            put_bounded(self._queue, ScanUpdate(results))
            try:
                await asyncio.wait_for(
                    self._scan_wakeup.wait(), timeout=self._scan_interval
                )
            except asyncio.TimeoutError:
                pass
            self._scan_wakeup.clear()

    def force_rescan(self) -> None:
        """Wake the scan loop to perform an immediate scan.

        Note: CoreWLAN throttles back-to-back scans (~5s floor); a
        forced scan within the throttle window will return [] from the
        backend. The event still fires so the UI can clear its 'last
        scanned Ns ago' counter.
        """
        if self._scan_wakeup is not None:
            self._scan_wakeup.set()

    def _maybe_emit_roam(self, conn: Connection | None) -> None:
        # A real roam is two consecutive *known* BSSIDs that differ.
        # Cases:
        # - both BSSIDs known and differ -> emit
        # - now disassociated -> reset (so reconnecting to the same AP
        #   doesn't synthesize a phantom roam later)
        # - BSSID is None mid-connection (Location Services denied) ->
        #   leave _last_bssid alone; we genuinely cannot tell whether
        #   the AP changed
        if conn is None:
            self._last_bssid = None
            self._last_channel = None
            self._last_ssid = None
            return
        if conn.bssid is None:
            return
        if self._last_bssid is not None and self._last_bssid != conn.bssid:
            put_bounded(
                self._queue,
                RoamEvent(
                    timestamp=conn.timestamp,
                    previous_bssid=self._last_bssid,
                    previous_channel=self._last_channel,
                    new_bssid=conn.bssid,
                    new_channel=conn.channel,
                    previous_ssid=self._last_ssid,
                    new_ssid=conn.ssid,
                    security=conn.security,
                ),
            )
        self._last_bssid = conn.bssid
        self._last_channel = conn.channel
        self._last_ssid = conn.ssid
