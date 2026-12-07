"""Daemon-thread offload pool for blocking I/O that must never stall shutdown.

``asyncio.to_thread`` and ``loop.run_in_executor(None, ...)`` submit work to
the event loop's default :class:`concurrent.futures.ThreadPoolExecutor`. Two
separate stdlib mechanisms block process exit until every in-flight task on
*any* ``ThreadPoolExecutor`` finishes:

1. ``asyncio.Runner.close()`` awaits ``loop.shutdown_default_executor()``.
2. ``concurrent.futures.thread._python_exit`` (registered via ``atexit``)
   joins every worker thread in ``_threads_queues``.

When a background blocking call (such as a companion relay HTTPS POST/GET to an
unreachable host, a slow CoreWLAN scan, or a reverse-DNS lookup) is mid-call
when the user presses ``q`` in the TUI, the alternate screen closes and the
terminal sits on a blank line for 5-30+ seconds waiting for those threads to
unwind.

This module provides a small bounded pool of plain ``threading.Thread(...,
daemon=True)`` workers backed by :class:`queue.SimpleQueue`. Plain daemon
threads are ignored by both ``shutdown_default_executor()`` and
``concurrent.futures``'s ``atexit`` hook, so process teardown returns to the
shell immediately.
"""

from __future__ import annotations

import asyncio
import contextvars
import queue
import threading
from typing import Any, Callable, ParamSpec, TypeVar

P = ParamSpec("P")
T = TypeVar("T")

_WorkItem = tuple[
    asyncio.AbstractEventLoop,
    asyncio.Future[Any],
    contextvars.Context,
    Callable[..., Any],
    tuple[Any, ...],
    dict[str, Any],
]


def _set_result(fut: asyncio.Future[Any], result: Any) -> None:
    if not fut.done():
        fut.set_result(result)


def _set_exception(fut: asyncio.Future[Any], exc: BaseException) -> None:
    if not fut.done():
        fut.set_exception(exc)


class DaemonThreadPool:
    """Bounded pool of plain daemon threads that never block interpreter exit."""

    def __init__(self, *, max_workers: int = 32, name_prefix: str = "diting-daemon") -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self._max_workers = max_workers
        self._name_prefix = name_prefix
        self._queue: queue.SimpleQueue[_WorkItem] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._workers = 0
        self._busy = 0
        self._pending = 0

    def submit(
        self,
        fn: Callable[P, T],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> asyncio.Future[T]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[T] = loop.create_future()
        ctx = contextvars.copy_context()

        need_worker = False
        idx = 0
        with self._lock:
            self._pending += 1
            if (self._busy + self._pending) > self._workers and self._workers < self._max_workers:
                self._workers += 1
                idx = self._workers
                need_worker = True

        self._queue.put((loop, fut, ctx, fn, args, kwargs))
        if need_worker:
            t = threading.Thread(
                target=self._worker,
                name=f"{self._name_prefix}-{idx}",
                daemon=True,
            )
            t.start()
        return fut

    def _worker(self) -> None:
        while True:
            loop, fut, ctx, fn, args, kwargs = self._queue.get()
            with self._lock:
                self._pending -= 1
                self._busy += 1
            try:
                if fut.cancelled() or loop.is_closed():
                    continue
                try:
                    result = ctx.run(fn, *args, **kwargs)
                except BaseException as exc:  # noqa: BLE001 — keep worker alive
                    if not fut.done() and not loop.is_closed():
                        try:
                            loop.call_soon_threadsafe(_set_exception, fut, exc)
                        except RuntimeError:
                            pass
                else:
                    if not fut.done() and not loop.is_closed():
                        try:
                            loop.call_soon_threadsafe(_set_result, fut, result)
                        except RuntimeError:
                            pass
            finally:
                with self._lock:
                    self._busy -= 1


_DEFAULT_POOL = DaemonThreadPool()


async def run_daemon(
    fn: Callable[P, T],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Run blocking ``fn(*args, **kwargs)`` on a plain daemon thread.

    Drop-in replacement for :func:`asyncio.to_thread` for background probes and
    network I/O that must not block ``asyncio.run()`` or interpreter shutdown.
    """
    return await _DEFAULT_POOL.submit(fn, *args, **kwargs)
