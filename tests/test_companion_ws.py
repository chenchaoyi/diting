"""Tests for Phase 4A: custom default relay URL, silent header, and stdlib WSS wake client."""

from __future__ import annotations

import asyncio
import json
import struct

from diting import companion
from diting.companion.relay_client import RelayClient, SILENT_HEADER
from diting.companion.ws_client import (
    OP_CLOSE,
    OP_PING,
    OP_PONG,
    OP_TEXT,
    compute_accept_key,
    encode_client_frame,
    read_frame,
    run_ws_session,
)


def _server_frame(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


def test_default_relay_url_and_ws_url_and_silent_header() -> None:
    assert companion.DEFAULT_RELAY_URL == "https://diting-relay.ccy.dev"

    sent: list[tuple[str, dict[str, str], bytes]] = []

    def transport(url: str, headers: dict[str, str], body: bytes) -> int:
        sent.append((url, dict(headers), body))
        return 200

    client = RelayClient("https://diting-relay.ccy.dev", "ch-1", "tok-1", transport=transport)
    assert client.ws_url("desktop") == "wss://diting-relay.ccy.dev/v1/channel/ch-1/ws?role=desktop"
    assert client.ws_url("mobile") == "wss://diting-relay.ccy.dev/v1/channel/ch-1/ws?role=mobile"

    env = {"v": 1, "ch": "ch-1", "seq": 1, "ts": "2026-12-06T12:00:00+08:00", "n": "n", "ct": "c"}
    client.enqueue(env, category=None, summary=None, silent=True)
    report = client.flush()
    assert report.sent == 1
    assert len(sent) == 1
    assert sent[0][1].get(SILENT_HEADER) == "1"
    assert "push" not in json.loads(sent[0][2].decode("utf-8"))


def test_encode_and_read_frame_round_trip() -> None:
    async def _run() -> None:
        raw = encode_client_frame(OP_TEXT, b'{"kind":"command"}', mask_key=b"\x01\x02\x03\x04")
        reader = asyncio.StreamReader()
        reader.feed_data(raw)
        reader.feed_eof()
        frame = await read_frame(reader)
        assert frame == (OP_TEXT, b'{"kind":"command"}')

    asyncio.run(_run())


def test_run_ws_session_handshake_ping_pong_and_command_message() -> None:
    async def _run() -> None:
        received_on_server: list[tuple[int, bytes]] = []
        received_on_client: list[dict] = []

        async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                req_headers: dict[str, str] = {}
                first = await reader.readline()
                assert b"GET /v1/channel/ch-1/ws?role=desktop HTTP/1.1" in first
                while True:
                    line = await reader.readline()
                    if not line or line == b"\r\n":
                        break
                    k, v = line.decode("latin-1").split(":", 1)
                    req_headers[k.strip().lower()] = v.strip()
                assert req_headers.get("authorization") == "Bearer tok-secret"
                accept = compute_accept_key(req_headers["sec-websocket-key"])
                resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                )
                writer.write(resp.encode("ascii"))
                # Send a WS ping (client should reply with masked pong), then a command JSON frame, then close.
                writer.write(_server_frame(OP_PING, b"hi"))
                writer.write(_server_frame(OP_TEXT, json.dumps({"kind": "command", "envelope": {"seq": 7}}).encode("utf-8")))
                await writer.drain()
                pong = await read_frame(reader)
                assert pong is not None
                received_on_server.append(pong)
                writer.write(_server_frame(OP_CLOSE, b""))
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            await run_ws_session(
                f"ws://127.0.0.1:{port}/v1/channel/ch-1/ws?role=desktop",
                {"authorization": "Bearer tok-secret", "user-agent": "diting-companion/1"},
                received_on_client.append,
                connect_timeout=3.0,
                heartbeat_s=5.0,
            )
        finally:
            server.close()
            await server.wait_closed()

        assert received_on_server == [(OP_PONG, b"hi")]
        assert received_on_client == [{"kind": "command", "envelope": {"seq": 7}}]

    asyncio.run(_run())
