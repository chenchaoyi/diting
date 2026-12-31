"""Minimal zero-dependency asyncio RFC 6455 full-duplex WebSocket client.

Connects to the companion relay's Durable Object endpoint
(``wss://<relay>/v1/channel/<id>/ws?role=desktop``) so:
1. Incoming mobile commands (``{"kind": "command", "envelope": ...}``) arrive
   in ~50-300 ms and are unsealed directly in memory without a cold HTTP GET.
2. Outbound sealed camera frames (``{"kind": "media", "envelope": ...}``) ride
   the already-open TLS socket directly through ``ChannelHub`` in memory
   (zero D1 writes, zero cold TCP+TLS handshakes) via :class:`WsSessionBridge`.

Always fails soft: any network/TLS/handshake error backs off and lets Keep-Alive
HTTP polling/uploading continue seamlessly.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import ssl
import struct
import threading
import time
from collections import deque
from typing import Any, Callable
from urllib.parse import urlparse

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

_MAX_FRAME_BYTES = 2 * 1024 * 1024


class WSAuthError(ConnectionError):
    """Raised when the relay rejects the WebSocket handshake with HTTP 401/403."""


class WsSessionBridge:
    """Thread-safe outbound bridge into the active asyncio WebSocket session.

    Media frames use latest-frame replacement inside the outbound buffer so a
    momentary TCP send stall never queues stale video frames behind old ones.
    """

    def __init__(self, *, max_pending: int = 8) -> None:
        self._lock = threading.Lock()
        self._max_pending = max(2, int(max_pending))
        self._connected = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._notify_event: asyncio.Event | None = None
        self._outbox: deque[
            tuple[str | None, bytes, threading.Event | None, list[bool] | None]
        ] = deque()

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    def _clear_outbox_unlocked(self, *, ok: bool) -> None:
        while self._outbox:
            _k, _b, ev, ok_cell = self._outbox.popleft()
            if ok_cell is not None:
                ok_cell[0] = ok
            if ev is not None:
                ev.set()

    def attach(
        self,
        loop: asyncio.AbstractEventLoop,
        notify_event: asyncio.Event,
    ) -> None:
        with self._lock:
            self._clear_outbox_unlocked(ok=False)
            self._loop = loop
            self._notify_event = notify_event
            self._connected = True

    def detach(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        with self._lock:
            if loop is not None and self._loop is not loop:
                return
            self._connected = False
            self._loop = None
            self._notify_event = None
            self._clear_outbox_unlocked(ok=False)

    def pop_next_item(
        self,
    ) -> tuple[bytes, threading.Event | None, list[bool] | None] | None:
        with self._lock:
            if not self._outbox:
                return None
            _kind, data, ev, ok_cell = self._outbox.popleft()
            return data, ev, ok_cell

    def pop_next(self) -> bytes | None:
        item = self.pop_next_item()
        return item[0] if item is not None else None

    def send_json(
        self,
        obj: dict[str, Any],
        *,
        replace_kind: str | None = None,
        wait_timeout: float | None = None,
    ) -> bool:
        """Enqueue a JSON message onto the live WebSocket from any thread.

        When ``wait_timeout`` is set, blocks up to ``wait_timeout`` seconds for
        the asyncio writer to flush the frame onto the TLS socket so callers
        observe real upload congestion and fail over to HTTP on socket stall.
        """
        raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(raw) > _MAX_FRAME_BYTES:
            return False
        done_ev = threading.Event() if wait_timeout is not None else None
        ok_cell: list[bool] | None = [False] if wait_timeout is not None else None
        with self._lock:
            if not self._connected or self._loop is None or self._notify_event is None:
                return False
            if replace_kind is not None and self._outbox:
                kept: deque[
                    tuple[str | None, bytes, threading.Event | None, list[bool] | None]
                ] = deque()
                for k, b, ev_old, ok_old in self._outbox:
                    if k == replace_kind:
                        if ok_old is not None:
                            ok_old[0] = True
                        if ev_old is not None:
                            ev_old.set()
                    else:
                        kept.append((k, b, ev_old, ok_old))
                self._outbox = kept
            while len(self._outbox) >= self._max_pending:
                _k_old, _b_old, ev_old, ok_old = self._outbox.popleft()
                if ok_old is not None:
                    ok_old[0] = False
                if ev_old is not None:
                    ev_old.set()
            self._outbox.append((replace_kind, raw, done_ev, ok_cell))
            loop = self._loop
            ev = self._notify_event
        try:
            loop.call_soon_threadsafe(ev.set)
        except RuntimeError:
            return False
        if done_ev is None or ok_cell is None:
            return True
        if not done_ev.wait(timeout=max(0.05, float(wait_timeout))):
            return False
        return bool(ok_cell[0])


def compute_accept_key(sec_key: str) -> str:
    digest = hashlib.sha1((sec_key + _WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def encode_client_frame(
    opcode: int,
    payload: bytes,
    *,
    mask_key: bytes | None = None,
) -> bytes:
    """Encode a single FIN=1, MASK=1 RFC 6455 client frame."""
    key = mask_key if mask_key is not None else os.urandom(4)
    if len(key) != 4:
        raise ValueError("mask_key must be 4 bytes")
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(key)
    masked = bytes(b ^ key[i & 3] for i, b in enumerate(payload))
    return bytes(header) + masked


async def _read_frame_ex(
    reader: asyncio.StreamReader,
) -> tuple[bool, int, bytes] | None:
    """Read one RFC 6455 frame; returns ``(fin, opcode, payload)`` or None on EOF."""
    try:
        hdr = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
    b0, b1 = hdr[0], hdr[1]
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    try:
        if length == 126:
            (length,) = struct.unpack("!H", await reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await reader.readexactly(8))
        if length > _MAX_FRAME_BYTES:
            return None
        mask_key = await reader.readexactly(4) if masked else None
        data = await reader.readexactly(length)
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
    if mask_key is not None:
        data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
    return fin, opcode, data


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    """Read one RFC 6455 frame; returns ``(opcode, payload)`` or None on EOF."""
    res = await _read_frame_ex(reader)
    if res is None:
        return None
    _fin, opcode, data = res
    return opcode, data


_SHARED_SSL_CTX: ssl.SSLContext | None = None
_SHARED_SSL_LOCK = threading.Lock()


def _default_ssl_context() -> ssl.SSLContext:
    global _SHARED_SSL_CTX
    with _SHARED_SSL_LOCK:
        if _SHARED_SSL_CTX is None:
            _SHARED_SSL_CTX = ssl.create_default_context()
        return _SHARED_SSL_CTX


async def run_ws_session(
    ws_url: str,
    headers: dict[str, str],
    on_message: Callable[[dict[str, Any]], None],
    *,
    connect_timeout: float = 10.0,
    heartbeat_s: float = 30.0,
    pong_timeout_s: float = 10.0,
    ssl_context: ssl.SSLContext | None = None,
    bridge: WsSessionBridge | None = None,
) -> None:
    """Run one full-duplex WebSocket session until the peer closes or errors."""
    parsed = urlparse(ws_url)
    if parsed.scheme not in ("ws", "wss") or not parsed.hostname:
        return
    use_tls = parsed.scheme == "wss"
    port = parsed.port or (443 if use_tls else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host_header = parsed.hostname if parsed.port is None else f"{parsed.hostname}:{parsed.port}"

    ctx = (ssl_context or _default_ssl_context()) if use_tls else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(parsed.hostname, port, ssl=ctx),
        timeout=connect_timeout,
    )
    loop = asyncio.get_running_loop()
    write_lock = asyncio.Lock()
    out_wake = asyncio.Event()
    writer_task: asyncio.Task[None] | None = None

    async def _send_raw_frame(opcode: int, data: bytes, *, timeout_s: float) -> None:
        async with write_lock:
            writer.write(encode_client_frame(opcode, data))
            await asyncio.wait_for(writer.drain(), timeout=timeout_s)

    async def _outbound_pump() -> None:
        assert bridge is not None
        while True:
            await out_wake.wait()
            out_wake.clear()
            while True:
                next_entry = bridge.pop_next_item()
                if next_entry is None:
                    break
                item, done_ev, ok_cell = next_entry
                try:
                    await _send_raw_frame(
                        OP_TEXT, item, timeout_s=max(connect_timeout, 8.0),
                    )
                except BaseException:
                    if ok_cell is not None:
                        ok_cell[0] = False
                    if done_ev is not None:
                        done_ev.set()
                    raise
                else:
                    if ok_cell is not None:
                        ok_cell[0] = True
                    if done_ev is not None:
                        done_ev.set()

    try:
        sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req_lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_header}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {sec_key}",
            "Sec-WebSocket-Version: 13",
        ]
        for k, v in headers.items():
            req_lines.append(f"{k}: {v}")
        req_lines.append("")
        req_lines.append("")
        writer.write("\r\n".join(req_lines).encode("ascii"))
        await asyncio.wait_for(writer.drain(), timeout=connect_timeout)

        status_line = await asyncio.wait_for(reader.readline(), timeout=connect_timeout)
        summary = status_line.decode("latin-1", errors="replace").strip()
        parts = summary.split(None, 2)
        status_code: int | None = None
        if len(parts) >= 2:
            try:
                status_code = int(parts[1])
            except ValueError:
                status_code = None
        if status_code != 101:
            if status_code in (401, 403):
                raise WSAuthError(f"WebSocket handshake unauthorized: {summary}")
            raise ConnectionError(f"WebSocket handshake rejected: {summary}")
        resp_headers: dict[str, str] = {}
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout=connect_timeout)
            if not line or line in (b"\r\n", b"\n"):
                break
            if b":" in line:
                hk, hv = line.decode("latin-1").split(":", 1)
                resp_headers[hk.strip().lower()] = hv.strip()
        if resp_headers.get("sec-websocket-accept") != compute_accept_key(sec_key):
            raise ConnectionError("WebSocket handshake Sec-WebSocket-Accept mismatch")

        if bridge is not None:
            bridge.attach(loop, out_wake)
            writer_task = asyncio.create_task(_outbound_pump())

        read_task: asyncio.Task[tuple[bool, int, bytes] | None] | None = None
        awaiting_pong = False
        ping_deadline: float | None = None
        frag_buf: bytearray | None = None
        try:
            while True:
                if read_task is None:
                    read_task = asyncio.create_task(_read_frame_ex(reader))
                if awaiting_pong and ping_deadline is not None:
                    wait_s = max(0.0, ping_deadline - time.monotonic())
                else:
                    wait_s = heartbeat_s
                wait_set: set[asyncio.Task[Any]] = {read_task}
                if writer_task is not None:
                    wait_set.add(writer_task)
                done, _pending = await asyncio.wait(
                    wait_set,
                    timeout=wait_s,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if writer_task is not None and writer_task in done:
                    # Propagate outbound write error so session reconnects cleanly.
                    writer_task.result()
                if not done or read_task not in done:
                    if awaiting_pong:
                        raise TimeoutError(
                            f"WebSocket pong timeout after {pong_timeout_s:.1f}s"
                        )
                    ping_body = json.dumps({"type": "ping"}).encode("utf-8")
                    await _send_raw_frame(OP_TEXT, ping_body, timeout_s=connect_timeout)
                    awaiting_pong = True
                    ping_deadline = time.monotonic() + pong_timeout_s
                    continue
                frame = read_task.result()
                read_task = None
                if frame is None:
                    return
                awaiting_pong = False
                ping_deadline = None
                fin, opcode, payload = frame
                if opcode == OP_CLOSE:
                    try:
                        await _send_raw_frame(OP_CLOSE, b"", timeout_s=connect_timeout)
                    except (OSError, asyncio.TimeoutError):
                        pass
                    return
                if opcode == OP_PING:
                    await _send_raw_frame(OP_PONG, payload, timeout_s=connect_timeout)
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode == OP_TEXT:
                    if not fin:
                        frag_buf = bytearray(payload)
                        continue
                    frag_buf = None
                    full_payload = payload
                elif opcode == OP_CONT:
                    if frag_buf is None:
                        continue
                    if len(frag_buf) + len(payload) > _MAX_FRAME_BYTES:
                        frag_buf = None
                        continue
                    frag_buf.extend(payload)
                    if not fin:
                        continue
                    full_payload = bytes(frag_buf)
                    frag_buf = None
                else:
                    continue
                try:
                    msg = json.loads(full_payload.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    continue
                if isinstance(msg, dict):
                    if msg.get("type") == "pong":
                        continue
                    on_message(msg)
        finally:
            if bridge is not None:
                bridge.detach(loop)
            if writer_task is not None and not writer_task.done():
                writer_task.cancel()
                try:
                    await writer_task
                except (asyncio.CancelledError, Exception):
                    pass
            if read_task is not None and not read_task.done():
                read_task.cancel()
                try:
                    await read_task
                except (asyncio.CancelledError, Exception):
                    pass
    finally:
        if bridge is not None:
            bridge.detach(loop)
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=0.8)
        except asyncio.TimeoutError:
            transport = getattr(writer, "transport", None)
            abort = getattr(transport, "abort", None)
            if callable(abort):
                try:
                    abort()
                except Exception:
                    pass
        except (asyncio.CancelledError, Exception):
            pass


async def ws_wake_loop(
    ws_url: str,
    headers: dict[str, str],
    on_message: Callable[[dict[str, Any]], None],
    *,
    min_backoff_s: float = 2.0,
    max_backoff_s: float = 60.0,
    stable_session_s: float = 15.0,
    heartbeat_s: float = 30.0,
    pong_timeout_s: float = 10.0,
    on_auth_error: Callable[[], None] | None = None,
    stop_on_auth_error: bool = True,
    bridge: WsSessionBridge | None = None,
) -> None:
    """Persistent reconnecting full-duplex WebSocket loop with exponential backoff."""
    backoff = min_backoff_s
    while True:
        started = time.monotonic()
        try:
            await run_ws_session(
                ws_url,
                headers,
                on_message,
                heartbeat_s=heartbeat_s,
                pong_timeout_s=pong_timeout_s,
                bridge=bridge,
            )
        except asyncio.CancelledError:
            raise
        except WSAuthError:
            if on_auth_error is not None:
                on_auth_error()
            if stop_on_auth_error:
                return
        except Exception:
            pass
        if time.monotonic() - started >= stable_session_s:
            backoff = min_backoff_s
        await asyncio.sleep(backoff)
        backoff = min(max_backoff_s, backoff * 2.0)
