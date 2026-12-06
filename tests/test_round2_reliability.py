"""Round 2 overnight self-test regression suite:
- Companion WebSocket pong liveness timeout (half-open TCP detection) &
  non-cancelling frame reader (no mid-frame byte stream corruption)
- WS HTTP 401/403 stop, RelayClient auth_rejected, and external unpair
  graceful shutdown for flush_loop / command_poll_loop (without resurrecting .seq)
- CLI unknown-flag rejection & consistent `--json` stderr error contract
- Mixed naive + timezone-aware timestamp handling in parsing, filter_since,
  insights, and replay
- `_helper.scan_with_error` and `_scan_ble` surfacing timeout/permission errors
"""

from __future__ import annotations

import asyncio
import json
import struct
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import _helper
from diting.analysis.parsing import _parse_ts, filter_since, sort_events_by_epoch
from diting.ble import BLEScanUpdate
from diting.cli.analyze_cmd import _run_analyze
from diting.cli.capture_cmd import _run_capture
from diting.cli.registry import _run_capabilities
from diting.cli.replay_cmd import _run_replay
from diting.cli.sensors_cmd import _run_calibrate, _run_scan, _run_status, _run_stream, _scan_ble, _scan_wifi
from diting.cli.setup_cmd import _run_setup, _run_update
from diting.cli.troubleshoot_cmd import _run_troubleshoot
from diting.companion import runtime as companion_runtime
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState, clear_state, seq_path_for
from diting.companion.ws_client import (
    OP_CLOSE,
    OP_TEXT,
    WSAuthError,
    compute_accept_key,
    read_frame,
    run_ws_session,
    ws_wake_loop,
)
from diting.insights import _parse_ts as insights_parse_ts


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


async def _accept_ws_handshake(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    req_headers: dict[str, str] = {}
    await reader.readline()
    while True:
        line = await reader.readline()
        if not line or line == b"\r\n":
            break
        k, v = line.decode("latin-1").split(":", 1)
        req_headers[k.strip().lower()] = v.strip()
    accept = compute_accept_key(req_headers["sec-websocket-key"])
    resp = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    )
    writer.write(resp.encode("ascii"))
    await writer.drain()


# ---------- 1. Companion WS pong liveness & non-cancelling read ----------


def test_ws_session_times_out_when_peer_ignores_ping() -> None:
    """A half-open TCP connection that never replies to `{"type":"ping"}` must
    fail with TimeoutError within heartbeat_s + pong_timeout_s."""

    async def _run() -> None:
        pings_seen: list[dict] = []

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await _accept_ws_handshake(reader, writer)
                frame = await read_frame(reader)
                if frame is not None and frame[0] == OP_TEXT:
                    pings_seen.append(json.loads(frame[1].decode("utf-8")))
                # Deliberately stay silent (simulate dead half-open socket).
                await asyncio.sleep(2.0)
            except Exception:
                pass
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(TimeoutError, match="pong timeout"):
                await run_ws_session(
                    f"ws://127.0.0.1:{port}/v1/channel/c1/ws?role=desktop",
                    {"authorization": "Bearer tok"},
                    lambda _msg: None,
                    connect_timeout=2.0,
                    heartbeat_s=0.05,
                    pong_timeout_s=0.08,
                )
        finally:
            server.close()
            await server.wait_closed()

        assert pings_seen == [{"type": "ping"}]

    asyncio.run(_run())


def test_ws_session_pong_preserves_mid_frame_read_integrity() -> None:
    """When heartbeat fires while a server frame is arriving in chunks, the
    persistent read_task must not be cancelled mid-frame and must deliver the
    complete message cleanly after pong."""

    async def _run() -> None:
        received: list[dict] = []

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await _accept_ws_handshake(reader, writer)
                # Wait for client ping, answer with pong, then send a split frame.
                ping_frame = await read_frame(reader)
                assert ping_frame is not None
                assert json.loads(ping_frame[1].decode("utf-8")) == {"type": "ping"}
                writer.write(_server_frame(OP_TEXT, json.dumps({"type": "pong"}).encode("utf-8")))
                await writer.drain()

                cmd_frame = _server_frame(
                    OP_TEXT,
                    json.dumps({"kind": "command", "envelope": {"seq": 42}}).encode("utf-8"),
                )
                # Write first half, pause longer than heartbeat_s so a ping fires mid-frame,
                # then write the second half + close.
                mid = len(cmd_frame) // 2
                writer.write(cmd_frame[:mid])
                await writer.drain()
                await asyncio.sleep(0.08)
                writer.write(cmd_frame[mid:])
                writer.write(_server_frame(OP_CLOSE, b""))
                await writer.drain()
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            await run_ws_session(
                f"ws://127.0.0.1:{port}/v1/channel/c1/ws?role=desktop",
                {"authorization": "Bearer tok"},
                received.append,
                connect_timeout=2.0,
                heartbeat_s=0.04,
                pong_timeout_s=0.3,
            )
        finally:
            server.close()
            await server.wait_closed()

        assert received == [{"kind": "command", "envelope": {"seq": 42}}]

    asyncio.run(_run())


def test_ws_wake_loop_stops_immediately_on_401_and_403() -> None:
    """HTTP 401/403 handshake rejection raises WSAuthError, invokes on_auth_error,
    and terminates ws_wake_loop instead of reconnecting forever."""

    async def _run(status_code: int) -> None:
        attempts = 0
        auth_errors = 0

        def _inc() -> None:
            nonlocal auth_errors
            auth_errors += 1

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal attempts
            attempts += 1
            try:
                await reader.read(4096)
                writer.write(
                    f"HTTP/1.1 {status_code} Unauthorized\r\nContent-Length: 0\r\n\r\n".encode("ascii")
                )
                await writer.drain()
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(WSAuthError):
                await run_ws_session(
                    f"ws://127.0.0.1:{port}/v1/channel/c1/ws?role=desktop",
                    {"authorization": "Bearer bad"},
                    lambda _msg: None,
                    connect_timeout=2.0,
                )
            attempts = 0
            await asyncio.wait_for(
                ws_wake_loop(
                    f"ws://127.0.0.1:{port}/v1/channel/c1/ws?role=desktop",
                    {"authorization": "Bearer bad"},
                    lambda _msg: None,
                    min_backoff_s=0.01,
                    on_auth_error=_inc,
                ),
                timeout=2.0,
            )
        finally:
            server.close()
            await server.wait_closed()

        assert attempts == 1
        assert auth_errors == 1

    for code in (401, 403):
        asyncio.run(_run(code))


# ---------- 2. External unpair & 401/403 shutdown in flush_loop / command_poll_loop ----------


def test_flush_loop_exits_cleanly_on_http_401() -> None:
    """Relay HTTP 401/403 marks client.auth_rejected and causes flush_loop to
    stop gracefully instead of hammering the relay forever."""
    posts = 0

    def tx(_url, _headers, _body) -> int:
        nonlocal posts
        posts += 1
        return 401

    client = RelayClient("https://r.example", "ch-1", "tok", transport=tx)
    client.enqueue({"seq": 1})
    st = PairingState.generate("https://r.example")
    sink = CompanionSink(st, client, PushPolicy())

    asyncio.run(asyncio.wait_for(companion_runtime.flush_loop(sink, interval=0.005), timeout=1.0))
    assert client.auth_rejected is True
    assert sink.is_unpaired() is True
    assert posts == 1
    assert sink.offer({"type": "insight", "code": "x", "severity": "warn"}) is False


def test_external_unpair_stops_flush_and_command_loops_without_resurrecting_seq(
    tmp_path: Path,
) -> None:
    """Running `diting companion unpair` (deleting the state file) must stop
    both flush_loop and command_poll_loop and prevent sink.offer() from
    recreating the deleted `.seq` cursor file."""
    path = tmp_path / "diting-companion.json"
    st = PairingState.generate("https://r.example")
    st.camera_enabled = True
    st.save(path)

    client = RelayClient(
        st.relay_url,
        st.channel,
        st.relay_token(),
        transport=lambda _u, _h, _b: 200,
        get_transport=lambda _u, _h: b'{"envelopes":[]}',
    )
    sink = CompanionSink(st, client, PushPolicy(), state_path=path)

    async def _run() -> None:
        flush_task = asyncio.create_task(companion_runtime.flush_loop(sink, interval=0.01))
        cmd_task = asyncio.create_task(
            companion_runtime.command_poll_loop(
                sink, interval=0.01, enable_ws=False
            )
        )
        await asyncio.sleep(0.03)
        # Simulate external `diting companion unpair`.
        assert clear_state(path) is True
        await asyncio.wait_for(asyncio.gather(flush_task, cmd_task), timeout=1.0)

    asyncio.run(_run())
    assert sink.is_unpaired() is True
    assert sink.offer({"type": "insight", "code": "x", "severity": "warn"}) is False
    assert not path.exists()
    assert not seq_path_for(path).exists()


# ---------- 3. CLI unknown flags & consistent `--json` error contract ----------


def test_cli_subcommands_reject_unknown_flags_and_honor_json_error_contract(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path / "sessions"))

    # status --bogus --json -> exit 2 + stderr JSON
    with pytest.raises(SystemExit) as exc:
        _run_status(["--bogus", "--json"])
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--bogus" in err["error"]

    # scan --bogus --json & scan --duration --json -> exit 2 + stderr JSON
    with pytest.raises(SystemExit) as exc:
        asyncio.run(_run_scan(["--bogus", "--json"]))
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--bogus" in err["error"]

    with pytest.raises(SystemExit) as exc:
        asyncio.run(_run_scan(["--json", "--duration"]))
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--duration" in err["error"]

    # capture start/stop --json errors emit structured JSON on stderr
    with pytest.raises(SystemExit) as exc:
        _run_capture(["start", "--json"])
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--name" in err["error"]

    with pytest.raises(SystemExit) as exc:
        _run_capture(["start", "--name", "demo", "--bogus", "--json"])
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--bogus" in err["error"]

    with pytest.raises(SystemExit) as exc:
        _run_capture(["stop", "--name", "nonexistent", "--json"])
    assert exc.value.code == 1
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 1 and "nonexistent" in err["error"]

    # replay --bogus --json -> exit 2 + stderr JSON
    with pytest.raises(SystemExit) as exc:
        _run_replay(["--bogus", "--json"])
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2 and "--bogus" in err["error"]

    # stream / calibrate unknown options -> exit 2
    with pytest.raises(SystemExit) as exc:
        asyncio.run(_run_stream(["--bogus"]))
    assert exc.value.code == 2
    assert "--bogus" in capsys.readouterr().err

    with pytest.raises(SystemExit) as exc:
        asyncio.run(_run_calibrate(["--bogus"]))
    assert exc.value.code == 2
    assert "--bogus" in capsys.readouterr().err


def test_analyze_troubleshoot_setup_update_capabilities_json_error_contract(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for fn, argv, needle in [
        (_run_analyze, ["--bogus", "--json"], "--bogus"),
        (_run_analyze, ["--since", "--json"], "--since"),
        (_run_troubleshoot, ["--bogus", "--json"], "--bogus"),
        (_run_troubleshoot, ["unknown-scene", "--json"], "unknown-scene"),
        (_run_setup, ["--bogus", "--json"], "--bogus"),
        (_run_update, ["--bogus", "--json"], "--bogus"),
        (_run_capabilities, ["--bogus", "--json"], "--bogus"),
    ]:
        with pytest.raises(SystemExit) as exc:
            fn(argv)
        assert exc.value.code == 2
        err = json.loads(capsys.readouterr().err)
        assert err["code"] == 2 and needle in err["error"]


# ---------- 4. Mixed naive + timezone-aware timestamp handling ----------


def test_mixed_naive_and_aware_timestamps_never_raise_typeerror(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    t_naive = _parse_ts("2026-05-21T11:50:00")
    t_aware = _parse_ts("2026-05-21T11:55:00+00:00")
    assert t_naive is not None and t_naive.tzinfo is not None
    assert t_aware is not None and t_aware.tzinfo is not None
    assert (t_aware - t_naive).total_seconds() == 300.0

    # insights._parse_ts also normalizes naive timestamps to UTC
    ins_dt = insights_parse_ts({"ts": "2026-05-21T11:50:00"})
    assert ins_dt is not None and ins_dt.tzinfo == timezone.utc

    events = [
        {"ts": "2026-05-21T11:50:00", "type": "roam"},
        {"ts": "2026-05-21T11:55:00+00:00", "type": "rf_stir"},
        {"ts": "2026-05-20T11:00:00", "type": "roam"},
    ]
    ordered = sort_events_by_epoch(events)
    assert len(ordered) == 3

    # filter_since with both aware and naive `now`
    aware_now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    naive_now = datetime(2026, 5, 21, 12, 0, 0)
    assert len(filter_since(events, timedelta(hours=1), now=aware_now)) == 2
    assert len(filter_since(events, timedelta(hours=1), now=naive_now)) == 2

    # replay with --speed > 0 across mixed naive + aware timestamps must not crash
    log_file = tmp_path / "mixed.jsonl"
    log_file.write_text(
        "\n".join(json.dumps(e) for e in events[:2]) + "\n", encoding="utf-8"
    )
    _run_replay([str(log_file), "--speed", "10000", "--json"])
    lines = [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(lines) == 2


# ---------- 5. Helper scan_with_error & BLE permission/failure surfacing ----------


def test_helper_scan_with_error_surfaces_timeout_exit_and_bad_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd=["diting-tianer", "scan"], timeout=12)

    monkeypatch.setattr(_helper.subprocess, "run", _timeout)
    rows, meta, err = _helper.scan_with_error("/fake/helper", timeout=5.0)
    assert rows == [] and meta == {} and err is not None and "timed out" in err

    monkeypatch.setattr(
        _helper.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=3, stdout=b"", stderr=b"denied"),
    )
    rows, meta, err = _helper.scan_with_error("/fake/helper")
    assert rows == [] and err is not None and "diting setup" in err

    monkeypatch.setattr(
        _helper.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout=b"not-json", stderr=b""),
    )
    rows, meta, err = _helper.scan_with_error("/fake/helper")
    assert rows == [] and err is not None and "malformed JSON" in err

    # _scan_wifi turns scan_with_error into RuntimeError instead of empty list
    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/helper")
    with pytest.raises(RuntimeError, match="malformed JSON"):
        _scan_wifi()


def test_scan_ble_stops_poller_and_surfaces_not_determined_and_error_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = False

    class _FakePoller:
        def __init__(self, _binary: str, **_kw) -> None:
            self.permission_state = "unknown"

        async def events(self):
            yield BLEScanUpdate(
                devices=(),
                connected=(),
                permission_state=self.permission_state,
            )
            await asyncio.sleep(5.0)

        def stop(self) -> None:
            nonlocal stopped
            stopped = True

    import diting.ble as ble_mod

    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/helper")
    monkeypatch.setattr(_helper, "bluetooth_authorization_status", lambda _b: "not_determined")
    monkeypatch.setattr(ble_mod, "BLEPoller", _FakePoller)

    with pytest.raises(RuntimeError, match="not_determined"):
        asyncio.run(_scan_ble(0.5))
    assert stopped is True

    # Also surfaces helper "error" (e.g., Bluetooth off) instead of returning []
    class _ErrorPoller(_FakePoller):
        def __init__(self, _binary: str, **_kw) -> None:
            super().__init__(_binary, **_kw)
            self.permission_state = "error"

    stopped = False
    monkeypatch.setattr(ble_mod, "BLEPoller", _ErrorPoller)
    with pytest.raises(RuntimeError, match="BLE scan failed"):
        asyncio.run(_scan_ble(0.5))
    assert stopped is True
