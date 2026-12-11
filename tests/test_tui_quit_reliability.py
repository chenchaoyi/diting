"""Regression tests for instant TUI quit under blackholed network / blocking I/O.

Covers:
1. ``run_daemon()`` uses plain daemon threads rather than the event loop's
   default ``ThreadPoolExecutor``, so ``asyncio.run()`` teardown never stalls
   waiting for a hung background call to unwind.
2. ``RelayClient.close()`` and ``flush(..., deadline_s=...)`` abort outbound
   flushes promptly without issuing further POSTs.
3. ``DitingApp.on_unmount()`` closes the companion sink without running a
   synchronous blocking HTTPS flush and stops ``BLEPoller``.
4. ``DitingApp._companion_flush()`` deduplicates overlapping ticks so a slow
   relay cannot pile up concurrent worker threads.
5. Pressing ``q`` in a paired ``DitingApp`` whose relay flush is mid-hang
   exits ``asyncio.run()`` in well under 1 second.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from typing import Any

import pytest

from diting.backend import Connection, ScanResult
from diting.companion.relay_client import RelayClient
from diting.daemon_pool import DaemonThreadPool, run_daemon
from diting.network import NetworkInventory
from diting.tui import DitingApp


class _QuietBackend:
    def get_connection(self) -> Connection | None:
        return None

    def scan(self) -> list[ScanResult]:
        return []


def test_run_daemon_returns_result_propagates_error_and_preserves_contextvars() -> None:
    var: contextvars.ContextVar[str] = contextvars.ContextVar("var", default="unset")
    var.set("diting-ctx")

    def _read_ctx(prefix: str) -> str:
        return f"{prefix}:{var.get()}"

    def _boom() -> None:
        raise ValueError("expected failure")

    async def _exercise() -> None:
        assert await run_daemon(_read_ctx, "ok") == "ok:diting-ctx"
        with pytest.raises(ValueError, match="expected failure"):
            await run_daemon(_boom)

    asyncio.run(_exercise())


def test_run_daemon_does_not_block_asyncio_run_shutdown() -> None:
    """Cancelling an awaited ``run_daemon`` call must let ``asyncio.run()``
    return immediately instead of blocking in ``shutdown_default_executor``."""
    entered = threading.Event()
    release = threading.Event()
    pool = DaemonThreadPool(max_workers=4, name_prefix="test-daemon")

    def _hung_call() -> str:
        entered.set()
        release.wait(timeout=10.0)
        return "late"

    async def _main() -> None:
        fut = pool.submit(_hung_call)
        while not entered.is_set():
            await asyncio.sleep(0.005)
        fut.cancel()
        with pytest.raises(asyncio.CancelledError):
            await fut

    started = time.monotonic()
    try:
        asyncio.run(_main())
        elapsed = time.monotonic() - started
    finally:
        release.set()

    assert elapsed < 0.5, f"asyncio.run() stalled for {elapsed:.2f}s on daemon offload"


def test_relay_client_close_and_deadline_abort_flush_promptly() -> None:
    # 1) close() before flush() -> zero POSTs, no failure bump.
    calls: list[int] = []
    client = RelayClient(
        "https://relay.example",
        "chan",
        "tok",
        transport=lambda _u, _h, _b: (calls.append(1) or 200),
    )
    client.enqueue({"seq": 1})
    client.enqueue({"seq": 2})
    client.close()
    report = client.flush()
    assert report.sent == 0
    assert report.pending == 2
    assert calls == []
    assert client.consecutive_failures == 0

    # 2) close() mid-flush -> stops before second envelope.
    sent_seqs: list[int] = []
    client2: RelayClient

    def _tx_close_after_first(_u: str, _h: dict[str, str], body: bytes) -> int:
        sent_seqs.append(len(sent_seqs) + 1)
        client2.close()
        return 200

    client2 = RelayClient("https://relay.example", "chan", "tok", transport=_tx_close_after_first)
    for seq in (1, 2, 3):
        client2.enqueue({"seq": seq})
    report2 = client2.flush()
    assert report2.sent == 1
    assert report2.pending == 2
    assert sent_seqs == [1]

    # 3) deadline_s -> stops once wall-clock budget is exhausted.
    budget_calls = 0

    def _slow_tx(_u: str, _h: dict[str, str], _b: bytes) -> int:
        nonlocal budget_calls
        budget_calls += 1
        time.sleep(0.03)
        return 200

    client3 = RelayClient("https://relay.example", "chan", "tok", transport=_slow_tx)
    for seq in range(1, 10):
        client3.enqueue({"seq": seq})
    report3 = client3.flush(deadline_s=0.05)
    assert 1 <= report3.sent < 9
    assert report3.pending == 9 - report3.sent


def test_diting_app_on_unmount_closes_sink_without_network_flush_and_stops_ble_poller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _SpySink:
        def __init__(self) -> None:
            self.closed = False
            self.flush_called = False
            self.client = RelayClient("https://relay.example", "c", "t", transport=lambda *_: 200)
            self.client.enqueue({"seq": 1})

        def set_familiarity(self, _store: Any) -> None:
            pass

        def offer(self, _payload: dict[str, Any]) -> bool:
            return False

        def flush(self, *_args: Any, **_kwargs: Any) -> None:
            self.flush_called = True
            raise AssertionError("on_unmount must not run a synchronous blocking flush")

        def close(self) -> None:
            self.closed = True

    class _SpyBlePoller:
        def __init__(self) -> None:
            self.stopped = False

        def stop(self) -> None:
            self.stopped = True

    spy_sink = _SpySink()
    spy_ble = _SpyBlePoller()
    monkeypatch.setattr("diting.companion.runtime.build_sink", lambda: spy_sink)
    monkeypatch.setattr("diting.companion.runtime.make_camera_driver", lambda *a, **kw: None)

    app = DitingApp(
        _QuietBackend(),
        NetworkInventory(),
        enable_latency=False,
        enable_environment=False,
        ble_helper_path="",
    )
    app._ble_poller = spy_ble  # type: ignore[assignment]
    app.on_unmount()

    assert spy_sink.closed is True
    assert spy_sink.flush_called is False
    assert spy_ble.stopped is True


def test_diting_app_companion_flush_skips_overlapping_inflight_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = threading.Event()
    release = threading.Event()
    flush_calls = 0

    class _SlowSink:
        def __init__(self) -> None:
            self.client = RelayClient("https://relay.example", "c", "t", transport=lambda *_: 200)
            self.client.enqueue({"seq": 1})

        def set_familiarity(self, _store: Any) -> None:
            pass

        def offer(self, _payload: dict[str, Any]) -> bool:
            return False

        def flush(self, max_batch: int | None = None, *, deadline_s: float | None = None):
            nonlocal flush_calls
            flush_calls += 1
            entered.set()
            release.wait(timeout=5.0)
            return self.client.flush(max_batch, deadline_s=deadline_s)

        def close(self) -> None:
            self.client.close()

    sink = _SlowSink()
    monkeypatch.setattr("diting.companion.runtime.build_sink", lambda: sink)
    monkeypatch.setattr("diting.companion.runtime.make_camera_driver", lambda *a, **kw: None)

    app = DitingApp(
        _QuietBackend(),
        NetworkInventory(),
        enable_latency=False,
        enable_environment=False,
        ble_helper_path="",
    )

    async def _run() -> None:
        first = asyncio.create_task(app._companion_flush())
        while not entered.is_set():
            await asyncio.sleep(0.005)
        # Second tick while first is still blocked must return immediately without
        # spawning another flush call.
        await app._companion_flush()
        assert flush_calls == 1
        release.set()
        await first

    try:
        asyncio.run(_run())
    finally:
        release.set()

    assert flush_calls == 1


def test_diting_app_quits_promptly_when_relay_flush_is_blackholed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end Textual quit: pressing ``q`` while a companion HTTPS POST is
    mid-hang must return from ``asyncio.run()`` immediately (< 1.0 s)."""
    in_post = threading.Event()
    release_post = threading.Event()

    def _blackholed_post(_url: str, _headers: dict[str, str], _body: bytes) -> int:
        in_post.set()
        release_post.wait(timeout=10.0)
        return 0

    client = RelayClient("https://relay.example", "c", "t", transport=_blackholed_post)
    client.enqueue({"seq": 1})

    class _BlackholedSink:
        def __init__(self) -> None:
            self.client = client

        def set_familiarity(self, _store: Any) -> None:
            pass

        def offer(self, _payload: dict[str, Any]) -> bool:
            return False

        def flush(self, max_batch: int | None = None, *, deadline_s: float | None = None):
            return self.client.flush(max_batch, deadline_s=deadline_s)

        def refresh_camera_enabled(self) -> bool:
            return False

        def close(self) -> None:
            self.client.close()

    monkeypatch.setattr("diting.companion.runtime.build_sink", lambda: _BlackholedSink())
    monkeypatch.setattr("diting.companion.runtime.make_camera_driver", lambda *a, **kw: None)
    monkeypatch.setattr(DitingApp, "_ensure_mdns_poller", lambda self: None)
    monkeypatch.setattr(DitingApp, "_ensure_lan_inventory_poller", lambda self: None)

    async def _run_app_and_quit() -> float:
        app = DitingApp(
            _QuietBackend(),
            NetworkInventory(),
            enable_latency=False,
            enable_environment=False,
            ble_helper_path="",
            lan_active_probe=False,
        )
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            flush_task = asyncio.create_task(app._companion_flush())
            while not in_post.is_set():
                await asyncio.sleep(0.005)
            t0 = time.monotonic()
            await pilot.press("q")
            flush_task.cancel()
            try:
                await flush_task
            except asyncio.CancelledError:
                pass
            return t0

    try:
        t0 = asyncio.run(_run_app_and_quit())
        total_quit_s = time.monotonic() - t0
    finally:
        release_post.set()

    assert total_quit_s < 1.0, f"TUI quit stalled for {total_quit_s:.2f}s on blackholed relay"
