"""Core behavioral & regression tests for `companion/ws_client.py`,
`companion/state.py`, `daemon.py`, `ble.py`, and all `@register` BLE decoders."""

from __future__ import annotations

import asyncio
import json
import plistlib
import struct
from datetime import datetime, timezone
from pathlib import Path

import pytest

from diting import ble, daemon, decoders
from diting.ble import BLEDevice
from diting.companion import state as cstate
from diting.companion.ws_client import (
    OP_CLOSE,
    OP_CONT,
    OP_PING,
    OP_PONG,
    OP_TEXT,
    compute_accept_key,
    read_frame,
    run_ws_session,
)


def _unmasked_server_frame(fin: bool, opcode: int, payload: bytes) -> bytes:
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    n = len(payload)
    if n < 126:
        header = bytes([b0, n])
    elif n < 65536:
        header = bytes([b0, 126]) + struct.pack("!H", n)
    else:
        header = bytes([b0, 127]) + struct.pack("!Q", n)
    return header + payload


async def _handshake_accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    raw = await reader.readuntil(b"\r\n\r\n")
    key = ""
    for line in raw.decode("latin1").splitlines():
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    accept = compute_accept_key(key)
    writer.write(
        (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("latin1")
    )
    await writer.drain()


def test_ws_client_extended_16bit_64bit_interleaved_ping_overflow_and_bad_accept() -> None:
    """Exercises RFC 6455 16-bit & 64-bit extended payload lengths, interleaved
    `OP_PING` inside a fragmented JSON text message, orphan `OP_CONT` ignore,
    `>2 MiB` frame overflow disconnect, and mismatched `Sec-WebSocket-Accept`."""

    async def _run():
        # 1. Bad Sec-WebSocket-Accept -> ConnectionError
        async def _bad_accept(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 101 Switching Protocols\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n"
                b"Sec-WebSocket-Accept: invalid-key\r\n\r\n"
            )
            await writer.drain()
            writer.close()

        srv_bad = await asyncio.start_server(_bad_accept, "127.0.0.1", 0)
        p_bad = srv_bad.sockets[0].getsockname()[1]
        async with srv_bad:
            with pytest.raises(ConnectionError, match="Sec-WebSocket-Accept"):
                await run_ws_session(
                    f"ws://127.0.0.1:{p_bad}/ws",
                    {"Authorization": "Bearer tok"},
                    lambda _m: None,
                )

        # 2. 16-bit (~400B), 64-bit (>65536B), orphan OP_CONT ignored, and fragmented
        # JSON text with an interleaved OP_PING answered by OP_PONG mid-fragment!
        received: list[dict] = []
        saw_pong = asyncio.Event()
        msg_16 = json.dumps({"kind": "m16", "pad": "A" * 400}).encode("utf-8")
        msg_64 = json.dumps({"kind": "m64", "pad": "B" * 66_000}).encode("utf-8")
        frag_full = json.dumps({"kind": "frag", "val": "hello-world"}).encode("utf-8")

        async def _good_server(reader, writer):
            await _handshake_accept(reader, writer)
            # Orphan OP_CONT before any OP_TEXT must be ignored safely
            writer.write(_unmasked_server_frame(True, OP_CONT, b"orphan"))
            writer.write(_unmasked_server_frame(True, OP_TEXT, msg_16))
            writer.write(_unmasked_server_frame(True, OP_TEXT, msg_64))
            # Fragment 1 (FIN=0, OP_TEXT) -> interleaved OP_PING -> Fragment 2 (FIN=1, OP_CONT)
            writer.write(_unmasked_server_frame(False, OP_TEXT, frag_full[:10]))
            writer.write(_unmasked_server_frame(True, OP_PING, b"hb"))
            writer.write(_unmasked_server_frame(True, OP_CONT, frag_full[10:]))
            writer.write(_unmasked_server_frame(True, OP_CLOSE, b""))
            await writer.drain()
            client_frame = await read_frame(reader)
            if client_frame is not None and client_frame == (OP_PONG, b"hb"):
                saw_pong.set()
            writer.close()

        srv_ok = await asyncio.start_server(_good_server, "127.0.0.1", 0)
        p_ok = srv_ok.sockets[0].getsockname()[1]
        async with srv_ok:
            await run_ws_session(
                f"ws://127.0.0.1:{p_ok}/ws",
                {"Authorization": "Bearer tok"},
                received.append,
                heartbeat_s=30.0,
            )
            await asyncio.wait_for(saw_pong.wait(), timeout=2.0)
        assert [m["kind"] for m in received] == ["m16", "m64", "frag"]
        assert received[2]["val"] == "hello-world"

        # 3. >2 MiB frame header terminates session cleanly without allocating 3 MiB
        received_overflow: list[dict] = []

        async def _overflow_srv(reader, writer):
            await _handshake_accept(reader, writer)
            writer.write(bytes([0x80 | OP_TEXT, 127]) + struct.pack("!Q", 3_000_000))
            writer.write(_unmasked_server_frame(True, OP_TEXT, b'{"kind":"after"}'))
            await writer.drain()
            writer.close()

        srv_ov = await asyncio.start_server(_overflow_srv, "127.0.0.1", 0)
        p_ov = srv_ov.sockets[0].getsockname()[1]
        async with srv_ov:
            await run_ws_session(
                f"ws://127.0.0.1:{p_ov}/ws",
                {},
                received_overflow.append,
            )
        assert received_overflow == []

    asyncio.run(_run())


def test_pairing_seq_cursor_recovers_from_corrupt_or_stale_channel_files(
    tmp_path: Path,
) -> None:
    """`next_seq` & `advance_seq_batch` recover monotonically when the `.seq`
    sidecar is corrupt JSON, carries a non-int `last_seq`, or belongs to a
    rotated channel."""
    state_path = tmp_path / "diting-companion.json"
    gen = cstate.PairingState.generate("https://diting-relay.ccy.dev")
    st = cstate.PairingState(
        version=gen.version,
        channel=gen.channel,
        key_b64=gen.key_b64,
        relay_url=gen.relay_url,
        last_seq=10,
    )
    st.save(state_path)
    seq_path = cstate.seq_path_for(state_path)

    # Corrupt `.seq` falls back to `diting-companion.json`'s `last_seq` (10 -> 11)
    seq_path.write_text("{corrupt-json", encoding="utf-8")
    loaded = cstate.load_state(state_path)
    assert loaded is not None and loaded.last_seq == 10
    assert loaded.next_seq(state_path) == 11

    # Stale channel `.seq` is ignored instead of poisoning a freshly paired channel
    seq_path.write_text(
        json.dumps({"channel": "other-channel", "last_seq": 99999}),
        encoding="utf-8",
    )
    loaded2 = cstate.load_state(state_path)
    assert loaded2 is not None and loaded2.last_seq == 10
    assert loaded2.persist_seq(state_path, min_seq=13) == 13
    saved_seq = json.loads(seq_path.read_text(encoding="utf-8"))
    assert saved_seq == {"channel": st.channel, "last_seq": 13}


def test_daemon_start_auto_refreshes_legacy_background_launchd_plist_and_tails_utf8_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard (Bug 8): `start_daemon` must detect and rewrite a legacy
    `dev.ccy.diting.daemon.plist` that still has `ProcessType=Background` or
    lacks `AssociatedBundleIdentifiers`, rather than only kickstarting the
    outdated v3.0.0 plist! Also verifies UTF-8 multibyte boundary safety in
    `tail_daemon_logs` and corrupt `daemon-status.json` resilience."""
    state_root = tmp_path / "state"
    agents_dir = tmp_path / "LaunchAgents"
    agents_dir.mkdir(parents=True)
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))
    monkeypatch.setattr(daemon.sys, "platform", "darwin")

    # Write a legacy v3.0.0 plist whose ProgramArguments[0] exists on disk,
    # ProcessType is still "Background", and AssociatedBundleIdentifiers is absent.
    fake_bin = tmp_path / "diting"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    plist_path = agents_dir / f"{daemon.DAEMON_LABEL}.plist"
    legacy_plist = {
        "Label": daemon.DAEMON_LABEL,
        "ProgramArguments": [str(fake_bin), "daemon", "run", "--scene", "office"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "WorkingDirectory": str(tmp_path),
    }
    plist_path.write_bytes(plistlib.dumps(legacy_plist, fmt=plistlib.FMT_XML))

    launchctl_calls: list[list[str]] = []

    def _fake_launchctl(args: list[str]) -> tuple[int, str]:
        launchctl_calls.append(list(args))
        return 0, ""

    running_seq = iter([(False, None), (True, {"pid": 4242, "started_at": "2026-12-30T00:00:00+00:00"})])
    monkeypatch.setattr(daemon, "_run_launchctl", _fake_launchctl)
    monkeypatch.setattr(daemon, "is_daemon_running", lambda *_a, **_kw: next(running_seq))

    res = daemon.start_daemon(root=state_root, wait_s=0.2)
    assert res["started"] is True and res["pid"] == 4242

    refreshed = plistlib.loads(plist_path.read_bytes())
    assert refreshed["ProcessType"] == "Standard"
    assert refreshed["AssociatedBundleIdentifiers"] == ["dev.ccy.diting.desktop"]
    assert "--scene" in refreshed["ProgramArguments"]
    assert "office" in refreshed["ProgramArguments"]
    assert any(c[0] == "bootstrap" for c in launchctl_calls)

    # Corrupt daemon-status.json + multibyte UTF-8 log tailing
    (state_root / "daemon-status.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(daemon, "is_daemon_running", lambda *_a, **_kw: (False, None))
    st = daemon.read_daemon_status(state_root)
    assert st["running"] is False and st["plist_installed"] is True

    logs_dir = daemon.daemon_logs_dir(state_root)
    logs_dir.mkdir(parents=True, exist_ok=True)
    utf8_lines = "\n".join(f"日志行-{i}-谛听守护正常" for i in range(30)) + "\n"
    (logs_dir / "daemon.out.log").write_bytes(utf8_lines.encode("utf-8"))
    tailed = daemon.tail_daemon_logs(root=state_root, lines=5)
    assert len(tailed["stdout"]) == 5
    assert tailed["stdout"][-1] == "日志行-29-谛听守护正常"


def test_ble_connected_advertising_handoff_and_all_registered_decoders_never_raise() -> None:
    """Verifies `ble.update_from_line` connected↔advertising isolation and runs a
    parameterized truncation & malformed-input fuzz sweep across every `@register`
    BLE decoder in `diting.decoders`."""
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    adv: dict[str, BLEDevice] = {}
    conn: dict[str, BLEDevice] = {}

    # Connected peripheral line populates `conn` without polluting `adv`
    line_conn = json.dumps(
        {
            "schema": 4,
            "id": "AA-BB-CC-11",
            "connected": True,
            "name": "Magic Trackpad",
            "services": ["1812"],
        }
    )
    vendors = {76: "Apple, Inc."}
    assert ble.update_from_line(adv, line_conn, vendors=vendors, now=t0, connected=conn) is None
    assert "aa-bb-cc-11" in conn and "aa-bb-cc-11" not in adv

    # Subsequent advertising line for the same peripheral populates `adv` cleanly
    line_adv = json.dumps(
        {
            "schema": 4,
            "id": "AA-BB-CC-11",
            "name": "Magic Trackpad",
            "rssi": -54,
            "cid": 76,
            "mfg": "4c0010050b1c112233",
            "services": ["1812"],
        }
    )
    assert ble.update_from_line(adv, line_adv, vendors=vendors, now=t0, connected=conn) is None
    assert "aa-bb-cc-11" in adv and "aa-bb-cc-11" in conn

    # `connected_snapshot` with empty ids prunes disconnected peripheral from `conn`
    line_snap = json.dumps({"schema": 4, "connected_snapshot": True, "ids": []})
    assert ble.update_from_line(adv, line_snap, vendors=vendors, now=t0, connected=conn) is None
    assert conn == {}
    assert "aa-bb-cc-11" in adv

    # Universal non-raising fuzz invariant across ALL registered BLE decoders
    registered = decoders.decoders()
    assert len(registered) >= 13

    seed_frames = [
        (0x004C, "4c000215" + "11" * 21, ()),  # iBeacon
        (0x004C, "4c0010050b1cdeadbeef", ()),  # Apple Continuity
        (0x004C, "4c000719010e2075aa30010000451212120000000000000000000000", ()),  # Apple Proximity
        (0x0006, "060001092002" + "aa" * 22, ()),  # Microsoft CDP
        (0x0499, "99040512fc5394c37c0004ffdc040c0af64200abcdef112233", ()),  # Ruuvi
        (0x038F, "8f03010203040506", ()),  # Xiaomi
        (0x0075, "75004204018060112233445501", ()),  # Samsung
        (0x011B, "1b010004010203040506", ()),  # HPE Aruba
        (0x027D, "7d0201020304", (("FDEE", "0102030405060708"),)),  # Huawei
        (None, None, (("FEAA", "10000263637907"),)),  # Eddystone
        (None, None, (("FE95", "712098004855b6658d38c1a409041002dc00"),)),  # MiBeacon
        (None, None, (("FCD2", "40016402c40903bf13"),)),  # BTHome v2
        (None, None, (("FCD2", "4100112233445566778899aabb"),)),  # BTHome encrypted
        (None, None, (("FE2C", "2b6337"),)),  # Fast Pair
        (None, None, (("FFF6", "00f00ff1ff0180"),)),  # Matter
        (0x0999, "9909deadbeef", (("FFFF", "zz-not-hex!!"),)),  # Generic + malformed hex
    ]

    for vid, mhex, sdata in seed_frames:
        max_len = max(len(mhex or ""), max((len(v) for _, v in sdata), default=0))
        for cut in range(0, max_len + 1, 2):
            sub_mhex = mhex[:cut] if mhex is not None else None
            sub_sdata = tuple((u, blob[:cut]) for u, blob in sdata)
            dev = BLEDevice(
                identifier="fuzz-id",
                name="Fuzz",
                vendor=None,
                vendor_id=vid,
                services=tuple(u for u, _ in sub_sdata),
                rssi_dbm=-60,
                is_connectable=True,
                first_seen=t0,
                last_seen=t0,
                ad_count=1,
                manufacturer_hex=sub_mhex,
                service_data=sub_sdata,
            )
            for dec_fn in registered:
                res = dec_fn(dev)
                assert res is None or isinstance(res, dict)
            combined = decoders.decode_all(dev)
            assert isinstance(combined, dict)
