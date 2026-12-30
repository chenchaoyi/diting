"""Minimal zero-dependency asyncio RFC 6455 WebSocket wake client.

Connects to the companion relay's Durable Object endpoint
(``wss://<relay>/v1/channel/<id>/ws?role=desktop``) so incoming mobile
commands wake ``command_poll_loop`` in ~50-200ms instead of waiting for
the next HTTP poll interval. Always fails soft: any network/TLS/handshake
error backs off and lets HTTP polling continue seamlessly.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import ssl
import struct
import time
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


async def run_ws_session(
    ws_url: str,
    headers: dict[str, str],
    on_message: Callable[[dict[str, Any]], None],
    *,
    connect_timeout: float = 10.0,
    heartbeat_s: float = 30.0,
    pong_timeout_s: float = 10.0,
    ssl_context: ssl.SSLContext | None = None,
) -> None:
    """Run one WebSocket session until the peer closes or errors."""
    parsed = urlparse(ws_url)
    if parsed.scheme not in ("ws", "wss") or not parsed.hostname:
        return
    use_tls = parsed.scheme == "wss"
    port = parsed.port or (443 if use_tls else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host_header = parsed.hostname if parsed.port is None else f"{parsed.hostname}:{parsed.port}"

    ctx = (ssl_context or ssl.create_default_context()) if use_tls else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(parsed.hostname, port, ssl=ctx),
        timeout=connect_timeout,
    )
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
                done, _pending = await asyncio.wait({read_task}, timeout=wait_s)
                if not done:
                    if awaiting_pong:
                        raise TimeoutError(
                            f"WebSocket pong timeout after {pong_timeout_s:.1f}s"
                        )
                    ping_body = json.dumps({"type": "ping"}).encode("utf-8")
                    writer.write(encode_client_frame(OP_TEXT, ping_body))
                    await asyncio.wait_for(writer.drain(), timeout=connect_timeout)
                    awaiting_pong = True
                    ping_deadline = time.monotonic() + pong_timeout_s
                    continue
                frame = read_task.result()
                read_task = None
                if frame is None:
                    return
                # Any frame received from the peer proves the TCP link is alive.
                awaiting_pong = False
                ping_deadline = None
                fin, opcode, payload = frame
                if opcode == OP_CLOSE:
                    writer.write(encode_client_frame(OP_CLOSE, b""))
                    try:
                        await asyncio.wait_for(writer.drain(), timeout=connect_timeout)
                    except (OSError, asyncio.TimeoutError):
                        pass
                    return
                if opcode == OP_PING:
                    writer.write(encode_client_frame(OP_PONG, payload))
                    await asyncio.wait_for(writer.drain(), timeout=connect_timeout)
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
            if read_task is not None and not read_task.done():
                read_task.cancel()
                try:
                    await read_task
                except (asyncio.CancelledError, Exception):
                    pass
    finally:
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
) -> None:
    """Persistent reconnecting WebSocket wake loop with exponential backoff."""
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
        # Reset backoff whenever the previous connection stayed healthy long
        # enough, even if it ended via a transient timeout / socket error.
        if time.monotonic() - started >= stable_session_s:
            backoff = min_backoff_s
        await asyncio.sleep(backoff)
        backoff = min(max_backoff_s, backoff * 2.0)
