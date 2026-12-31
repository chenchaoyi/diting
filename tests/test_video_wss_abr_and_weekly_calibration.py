"""Regression guards for full-duplex WSS + ABR video, Keep-Alive & priority relay
queues, CamStream teardown safety, 7-day score calibration, and rotating-BLE /
self-identity trust hygiene."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
from typing import Any

import pytest

from diting._helper import CamStream
from diting.companion import crypto
from diting.companion.camera import CameraSessionDriver
from diting.companion.lan_bridge import build_lan_snapshot_payload
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState
from diting.companion.ws_client import WsSessionBridge, run_ws_session
from diting.familiarity import FamiliarityStore, familiarity_key
from diting.lan import LANHost
from diting.outage_log import OutageRecord, OutageStore, OutageTracker
from diting.update import _terminate_menubar_and_wait_lock_release
from diting.weekly_report import build_weekly_report


# ---------------------------------------------------------------------------
# 1. HTTP/1.1 Keep-Alive socket reuse & priority two-lane RelayClient queue
# ---------------------------------------------------------------------------


def test_relay_client_reuses_single_keep_alive_tcp_socket_and_recovers_on_close() -> None:
    accepted_conns = 0
    reqs_seen = 0
    force_close_first = {"armed": True}
    lock = threading.Lock()

    class _KeepAliveHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            return

        def do_POST(self) -> None:  # noqa: N802
            nonlocal reqs_seen
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            with lock:
                reqs_seen += 1
                should_drop = reqs_seen == 3 and force_close_first["armed"]
                if should_drop:
                    force_close_first["armed"] = False
            if should_drop:
                # Simulate idle keep-alive socket EOF mid-flight; client must retry transparently.
                self.close_connection = True
                return
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(body)

    class _CountingServer(ThreadingHTTPServer):
        def get_request(self) -> tuple[Any, Any]:
            nonlocal accepted_conns
            sock, addr = super().get_request()
            with lock:
                accepted_conns += 1
            return sock, addr

    server = _CountingServer(("127.0.0.1", 0), _KeepAliveHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{server.server_port}"
    client = RelayClient(relay_url=url, channel="chTest1234567890", token="tok-test")
    try:
        # First two sequential POSTs MUST share 1 TCP connection.
        assert client.post_media({"v": 4, "seq": 1}) == 200
        assert client.post_media({"v": 4, "seq": 2}) == 200
        assert accepted_conns == 1

        # Request #3 hits server-side idle close and transparently reconnects once -> 200!
        assert client.post_media({"v": 4, "seq": 3}) == 200
        assert client.post_media({"v": 4, "seq": 4}) == 200
        assert accepted_conns == 2
    finally:
        client.close()
        server.shutdown()
        server.server_close()


def test_relay_client_two_lane_priority_queue_and_coalescing() -> None:
    sent_seqs: list[int] = []

    def _fake_transport(
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> int:
        doc = json.loads(body.decode("utf-8"))
        sent_seqs.append(int(doc["seq"]))
        return 202

    client = RelayClient(
        relay_url="https://relay.example.invalid",
        channel="chPriority123456",
        token="tok-priority",
        transport=_fake_transport,
    )
    # Enqueue 300 bulk items (caps at 256 in _bulk_queue, dropping oldest 1..44 -> keeps 45..300).
    for seq in range(1, 301):
        client.enqueue({"v": 4, "seq": seq, "kind": "ble"}, priority=False)

    # Enqueue two superseded desktop_status items and one lan_snapshot + command_ack on _high_queue.
    client.enqueue(
        {"v": 4, "seq": 9001, "kind": "status_old"},
        priority=True,
        coalesce_key="desktop_status",
    )
    client.enqueue(
        {"v": 4, "seq": 9002, "kind": "lan_1"},
        priority=True,
        coalesce_key="lan_snapshot",
    )
    client.enqueue(
        {"v": 4, "seq": 9003, "kind": "status_new"},
        priority=True,
        coalesce_key="desktop_status",
    )
    client.enqueue({"v": 4, "seq": 9004, "kind": "ack"}, priority=True)

    # Drain just the first 3 envelopes: ALL 3 high-priority items (with status_old coalesced
    # to status_new in place!) must flush BEFORE a single bulk BLE item!
    report = client.flush(max_batch=3)
    assert report.sent == 3
    assert report.pending == 256
    assert report.dropped == 44
    assert sent_seqs == [9002, 9003, 9004]


def test_push_policy_suppresses_anonymous_low_salience_ble_churn() -> None:
    policy = PushPolicy()
    # Anonymous rotating BLE sighting (low salience, no name, no familiarity, non-tracker) -> dropped!
    assert policy.should_push(
        {
            "type": "ble_device_seen",
            "salience": "low",
            "identifier": "a1b2c3d4",
            "vendor": "Microsoft",
        },
        now=100.0,
    ) is False

    # Named BLE peripheral -> still forwarded silently for baseline history.
    named_payload = {
        "type": "ble_device_seen",
        "salience": "low",
        "identifier": "b1b2c3d4",
        "name": "Living Room TV",
    }
    assert policy.should_push(named_payload, now=100.0) is True
    assert policy.is_silent(named_payload, now=100.0) is True

    # Personal tracker (AirTag) even at low salience -> still forwarded!
    assert policy.should_push(
        {
            "type": "ble_device_seen",
            "salience": "low",
            "identifier": "c1b2c3d4",
            "device_type": "AirTag",
        },
        now=100.0,
    ) is True


# ---------------------------------------------------------------------------
# 2. Full-duplex WebSocket command + media data plane with HTTP fallback
# ---------------------------------------------------------------------------


_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _encode_server_text_frame(text: str) -> bytes:
    payload = text.encode("utf-8")
    n = len(payload)
    header = bytearray([0x81])
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


async def _read_masked_client_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    head = await reader.readexactly(2)
    opcode = head[0] & 0x0F
    masked = (head[1] & 0x80) != 0
    assert masked, "RFC 6455 client frames MUST be masked"
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4)
    raw = bytearray(await reader.readexactly(length))
    for i in range(length):
        raw[i] ^= mask[i & 3]
    return opcode, bytes(raw)


def test_full_duplex_ws_delivers_command_and_streams_media_with_http_fallback(
    tmp_path: Path,
) -> None:
    key = os.urandom(32)
    channel = "chDuplexWs1234567890"
    http_command_gets = 0
    http_media_posts = 0

    def _fake_post(url: str, headers: dict[str, str], body: bytes) -> int:
        nonlocal http_media_posts
        if "/media" in url:
            http_media_posts += 1
            return 200
        return 202

    def _fake_get(url: str, headers: dict[str, str]) -> bytes | None:
        nonlocal http_command_gets
        if "/command" in url:
            http_command_gets += 1
        return None

    state = PairingState(
        version=4,
        channel=channel,
        key_b64=base64.b64encode(key).decode("ascii"),
        relay_url="http://127.0.0.1:9",
    )
    client = RelayClient(
        relay_url="http://127.0.0.1:9",
        channel=channel,
        token="tok-duplex",
        transport=_fake_post,
        get_transport=_fake_get,
    )
    sink = CompanionSink(
        state=state,
        client=client,
        policy=PushPolicy(),
        state_path=None,
    )
    bridge = WsSessionBridge()
    sink.attach_ws_bridge(bridge)

    received_ws_media: list[dict[str, Any]] = []
    media_received_ev = asyncio.Event()

    async def _run() -> None:
        now_dt = datetime.now(timezone.utc)
        exp_iso = (now_dt + timedelta(minutes=2)).isoformat()
        cmd_env = crypto.seal_command(
            key,
            channel=channel,
            seq=1,
            ts=now_dt.isoformat(),
            command={
                "cmd": "camera.start",
                "cmd_id": "ws-cmd-1",
                "exp": exp_iso,
                "args": {"interval_s": 0.4},
            },
        )

        async def _ws_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            req_raw = await reader.readuntil(b"\r\n\r\n")
            ws_key = ""
            for line in req_raw.decode("latin-1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    ws_key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(
                hashlib.sha1((ws_key + _WS_MAGIC).encode("ascii")).digest()
            ).decode("ascii")
            writer.write(
                (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode("ascii")
            )
            await writer.drain()

            # Push a sealed command frame directly over WebSocket!
            writer.write(_encode_server_text_frame(json.dumps({
                "kind": "command",
                "envelope": cmd_env,
            })))
            await writer.drain()

            # Read the media frame streamed back over the same WebSocket!
            while True:
                opcode, payload = await _read_masked_client_frame(reader)
                if opcode == 0x1:
                    doc = json.loads(payload.decode("utf-8"))
                    if doc.get("kind") == "media":
                        received_ws_media.append(doc)
                        media_received_ev.set()
                        break
            writer.close()

        srv = await asyncio.start_server(_ws_server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        wake = asyncio.Event()

        def _on_ws_message(msg: dict[str, Any]) -> None:
            if msg.get("kind") == "command" and isinstance(msg.get("envelope"), dict):
                if sink.ingest_ws_command(msg["envelope"]):
                    wake.set()

        ws_task = asyncio.create_task(
            run_ws_session(
                f"ws://127.0.0.1:{port}/v1/channel/{channel}/ws",
                {"authorization": "Bearer tok-duplex"},
                _on_ws_message,
                bridge=bridge,
            )
        )
        try:
            await asyncio.wait_for(wake.wait(), timeout=3.0)
            # drain_commands MUST return the WS command immediately without any HTTP GET!
            cmds = sink.drain_commands()
            assert len(cmds) == 1
            assert cmds[0]["cmd_id"] == "ws-cmd-1"
            assert http_command_gets == 0

            # send_frame MUST stream over the active WebSocket without HTTP /media POST!
            status = await asyncio.to_thread(
                sink.send_frame,
                {"seq": 1, "fmt": "jpeg", "w": 640, "h": 360, "b64": "QUJD"},
            )
            assert status == 200
            await asyncio.wait_for(media_received_ev.wait(), timeout=3.0)
            assert http_media_posts == 0
            assert len(received_ws_media) == 1
            opened = crypto.open_media(key, received_ws_media[0]["envelope"])
            assert opened["w"] == 640
            assert opened["b64"] == "QUJD"
        finally:
            ws_task.cancel()
            try:
                await ws_task
            except (asyncio.CancelledError, Exception):
                pass
            srv.close()
            await srv.wait_closed()

        # Once WebSocket is closed, send_frame seamlessly falls back to HTTP Keep-Alive!
        assert bridge.is_connected is False
        fallback_status = sink.send_frame(
            {"seq": 2, "fmt": "jpeg", "w": 480, "h": 270, "b64": "REVG"}
        )
        assert fallback_status == 200
        assert http_media_posts == 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 3. CameraSessionDriver 1-slot mailbox, keepalive self-heal, ABR & CamStream
# ---------------------------------------------------------------------------


class _FakeCamStream:
    def __init__(self, frames_iter: Any) -> None:
        self._frames_iter = frames_iter
        self.closed = False
        self.last_error: str | None = None

    def frames(self) -> Any:
        yield from self._frames_iter

    def close(self) -> None:
        self.closed = True


class _FakeCameraSink:
    def __init__(self, *, send_delay_s: float = 0.0) -> None:
        self.send_delay_s = send_delay_s
        self.commands: list[dict[str, Any]] = []
        self.sent_frames: list[dict[str, Any]] = []
        self.silent_events: list[dict[str, Any]] = []

    def drain_commands(self) -> list[dict[str, Any]]:
        out = list(self.commands)
        self.commands.clear()
        return out

    def send_frame(self, frame: dict[str, Any]) -> int:
        if self.send_delay_s > 0:
            time.sleep(self.send_delay_s)
        self.sent_frames.append(dict(frame))
        return 200

    def offer_silent(self, payload: dict[str, Any]) -> bool:
        self.silent_events.append(dict(payload))
        return True

    def flush(self, max_batch: int | None = None, *, deadline_s: float | None = None) -> int:
        return 0


def test_camera_driver_1slot_mailbox_drops_stale_intermediate_frames() -> None:
    sink = _FakeCameraSink(send_delay_s=0.28)
    first_send_entered = threading.Event()
    orig_send = sink.send_frame

    def _instrumented_send(frame: dict[str, Any]) -> int:
        first_send_entered.set()
        return orig_send(frame)

    sink.send_frame = _instrumented_send  # type: ignore[method-assign]

    def _open_stream(**kwargs: Any) -> Any:
        def _gen() -> Any:
            yield {"fmt": "jpeg", "w": 640, "h": 360, "b64": "F1"}
            first_send_entered.wait(timeout=2.0)
            # Emit F2, F3, F4 rapidly while F1 is still uploading over the slow link!
            yield {"fmt": "jpeg", "w": 640, "h": 360, "b64": "F2"}
            yield {"fmt": "jpeg", "w": 640, "h": 360, "b64": "F3"}
            yield {"fmt": "jpeg", "w": 640, "h": 360, "b64": "F4"}
            time.sleep(0.35)

        return _FakeCamStream(_gen())

    exp_iso = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    driver = CameraSessionDriver(
        sink=sink,
        open_stream=_open_stream,
        camera_allowed=lambda: True,
    )
    sink.commands.append({
        "cmd": "camera.start",
        "cmd_id": "mb-1",
        "exp": exp_iso,
        "args": {"interval_s": 0.4},
    })
    driver.tick()
    try:
        deadline = time.monotonic() + 2.5
        while len(sink.sent_frames) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        b64s = [f["b64"] for f in sink.sent_frames]
        # Frame 1 goes first; stale F2 & F3 were overwritten in the 1-slot mailbox by newest F4!
        assert b64s == ["F1", "F4"]
        # Healthy start MUST NOT emit any command_ack (NACK-only contract).
        assert not any(e.get("type") == "command_ack" for e in sink.silent_events)
    finally:
        driver.stop()


def test_camera_driver_self_heals_on_keepalive_and_abr_downshifts_on_slow_uplink() -> None:
    opened_configs: list[dict[str, Any]] = []
    sink = _FakeCameraSink(send_delay_s=0.08)

    def _open_stream(**kwargs: Any) -> Any:
        opened_configs.append(dict(kwargs))

        def _gen() -> Any:
            for idx in range(4):
                yield {
                    "fmt": "jpeg",
                    "b64": f"W{kwargs['width']}_{idx}",
                    "w": int(kwargs["width"]),
                    "h": int(kwargs["height"]),
                }
            time.sleep(0.25)

        return _FakeCamStream(_gen())

    exp_iso = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    driver = CameraSessionDriver(
        sink=sink,
        open_stream=_open_stream,
        abr_slow_threshold_s=0.05,
        camera_allowed=lambda: True,
    )
    # Driver starts inactive; an incoming camera.keepalive carrying args MUST self-heal the session!
    assert driver.active is False
    sink.commands.append({
        "cmd": "camera.keepalive",
        "cmd_id": "ka-heal-1",
        "exp": exp_iso,
        "args": {"interval_s": 0.25, "width": 960, "height": 540, "quality": 0.55},
    })
    driver.tick()
    try:
        deadline = time.monotonic() + 2.5
        while len(opened_configs) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert driver.active is True
        assert len(opened_configs) >= 2
        assert (opened_configs[0]["width"], opened_configs[0]["height"]) == (960, 540)
        # After 2 slow sends (>= 0.05s), closed-loop ABR hot-swaps camstream to 480x270 @ q=0.38!
        assert (opened_configs[1]["width"], opened_configs[1]["height"]) == (480, 270)
        assert opened_configs[1]["quality"] == pytest.approx(0.38)
    finally:
        driver.stop()


def test_camstream_concurrent_close_never_raises_closed_file_value_error_or_self_killpg() -> None:
    # Deliberately omit start_new_session=True to ALSO guard against CamStream.close()
    # calling os.killpg() on its own caller process group!
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import json, sys, time\n"
                "for _ in range(500):\n"
                "    sys.stdout.write(json.dumps({'schema':1,'fmt':'jpeg','w':320,'h':180,'b64':'QUJD'})+'\\n')\n"
                "    sys.stdout.flush()\n"
                "    time.sleep(0.01)\n"
            ),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    stream = CamStream(proc)
    errors: list[BaseException] = []
    first_frame = threading.Event()
    seen = 0

    def _reader() -> None:
        nonlocal seen
        try:
            for _frame in stream.frames():
                seen += 1
                first_frame.set()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=_reader)
    t.start()
    assert first_frame.wait(timeout=5.0), "child python frame generator did not emit first frame"
    stream.close()
    t.join(timeout=3.0)
    assert not t.is_alive()
    assert errors == []
    assert seen >= 1


# ---------------------------------------------------------------------------
# 4. 7-day weekly health calibration, CoPP tolerance & familiarity hygiene
# ---------------------------------------------------------------------------


def test_outage_tracker_tolerates_single_wan_ping_jitter_during_router_copp(
    tmp_path: Path,
) -> None:
    records: list[OutageRecord] = []
    store = OutageStore(tmp_path / "outages-copp.jsonl")
    store.append = lambda rec: records.append(rec)  # type: ignore[method-assign]

    mono = {"t": 100.0}
    wall = {"t": 1767150000.0}
    base_dt = datetime(2026, 12, 31, 4, 0, tzinfo=timezone.utc)

    def _ts() -> datetime:
        return base_dt + timedelta(seconds=mono["t"] - 100.0)

    tracker = OutageTracker(
        store,
        loss_threshold=3,
        monotonic=lambda: mono["t"],
        wall_clock=lambda: wall["t"],
    )
    tracker.observe_sample(target="wan", lost=False, ts=_ts(), ssid="Meituan")
    # Single WAN ping drop (< loss_threshold=3) 2s later MUST NOT disable WAN healthy window!
    mono["t"] += 2.0
    wall["t"] += 2.0
    tracker.observe_sample(target="wan", lost=True, ts=_ts(), ssid="Meituan")
    assert tracker.is_wan_healthy(now_mono=mono["t"], ts=_ts()) is True

    # Four consecutive router ICMP drops while WAN forwarding is still up -> suppressed as CoPP!
    for _ in range(4):
        mono["t"] += 0.5
        wall["t"] += 0.5
        tracker.observe_sample(target="router", lost=True, ts=_ts(), ssid="Meituan")
    assert "router" not in tracker.active_targets
    assert records == []


def test_weekly_report_filters_isolated_router_copp_and_preserves_daily_convexity(
    tmp_path: Path,
) -> None:
    ref = datetime(2026, 12, 31, 4, 0, tzinfo=timezone.utc)
    outage_path = tmp_path / "outages.jsonl"
    outage_store = OutageStore(outage_path)

    # Reproduce the exact live office pattern: 24h monitored window across Dec 30 -> Dec 31
    # with 37 isolated 2.5s router loss_burst blips and ZERO WAN/Wi-Fi outages.
    start_base = ref - timedelta(hours=23)
    for idx in range(37):
        s = start_base + timedelta(minutes=idx * 35)
        outage_store.append(
            OutageRecord(
                started_at=s.isoformat(),
                ended_at=(s + timedelta(seconds=2.5)).isoformat(),
                duration_s=2.5,
                cause="loss_burst",
                target="router",
                peak_loss_pct=100.0,
                ssid="Meituan",
            )
        )

    events_log = tmp_path / "daemon-events.jsonl"
    events_log.write_text(
        json.dumps({"type": "session_meta", "timestamp": (ref - timedelta(hours=24)).isoformat()})
        + "\n",
        encoding="utf-8",
    )

    fam_path = tmp_path / "familiarity.json"
    fam = FamiliarityStore(path=fam_path)
    # Seed self-hostname, rotating MS CDP 06000109..., all-zero hex, and a real named BLE device across 2 days.
    day_prev = ref - timedelta(hours=20)
    day_cur = ref - timedelta(hours=2)
    for ts_obs in (day_prev, day_cur):
        fam.observe_seen("ble:vn:None/ccy-MBP2024-M4-Office-7", "ble", now=ts_obs)
        fam.observe_seen("ble:06000109202235d8a9b17b", "ble", now=ts_obs)
        fam.observe_seen("ble:00000000000000000000", "ble", now=ts_obs)
        fam.observe_seen("ble:vn:None/BYJX_5E91__MOS", "ble", now=ts_obs)
    fam.observe_left("ble:vn:None/ccy-MBP2024-M4-Office-7", 3600.0)
    fam.observe_left("ble:06000109202235d8a9b17b", 7200.0)
    fam.observe_left("ble:00000000000000000000", 7200.0)
    fam.observe_left("ble:vn:None/BYJX_5E91__MOS", 1800.0)
    fam.flush()

    report = build_weekly_report(
        days=7,
        now=ref,
        outage_store=outage_store,
        familiarity_path=fam_path,
        logs_dirs=[tmp_path],
    )
    # Must NEVER produce 40/100 F on isolated router CoPP blips; overall >= min(daily_scores).
    assert report["outage_count"] == 0
    assert report["score"] >= 85
    assert report["grade"] in {"A", "B"}
    if report["daily_scores"]:
        assert report["score"] >= min(report["daily_scores"])

    idents = [item["id"] for item in report["devices"]["top_unconfirmed"]]
    assert "BYJX_5E91__MOS" in idents
    assert not any("vn:" in ident for ident in idents)
    assert not any("06000109" in ident for ident in idents)
    assert not any("00000000" in ident for ident in idents)

    # Mutation sanity: genuine 5-minute WAN outages MUST still degrade the score meaningfully!
    for idx in range(4):
        s = ref - timedelta(hours=idx * 4 + 1)
        outage_store.append(
            OutageRecord(
                started_at=s.isoformat(),
                ended_at=(s + timedelta(seconds=300)).isoformat(),
                duration_s=300.0,
                cause="wan_unreachable",
                target="wan",
                peak_loss_pct=100.0,
                ssid="Meituan",
            )
        )
    degraded = build_weekly_report(
        days=7,
        now=ref,
        outage_store=outage_store,
        familiarity_path=fam_path,
        logs_dirs=[tmp_path],
    )
    assert degraded["attribution"]["wan"]["count"] == 4
    assert degraded["outage_count"] >= 4
    assert degraded["score"] < report["score"]


def test_familiarity_excludes_rotating_cdp_samsung_zero_and_confirms_self_gateway(
    tmp_path: Path,
) -> None:
    # Microsoft CDP (0x0006) rotating payloads fold to coarse vendor group, NOT unique ble:0600... keys!
    k_ms_1 = familiarity_key(
        "ble",
        vendor_id=0x0006,
        manufacturer_hex="060001092022aaaaaaaaaa",
        vendor="Microsoft",
    )
    k_ms_2 = familiarity_key(
        "ble",
        vendor_id=0x0006,
        manufacturer_hex="060001092022bbbbbbbbbb",
        vendor="Microsoft",
    )
    assert k_ms_1 == "ble:vg:Microsoft"
    assert k_ms_2 == "ble:vg:Microsoft"

    # Samsung Continuity (0x0075) and all-zero payloads also avoid raw ble:<hex> per-packet explosion.
    k_sam = familiarity_key(
        "ble",
        vendor_id=0x0075,
        manufacturer_hex="7500420401806011223344",
        vendor="Samsung",
    )
    assert k_sam == "ble:vg:Samsung"

    k_zero = familiarity_key(
        "ble",
        vendor_id=0x0157,
        manufacturer_hex="57010000000000000000",
        name="Mi Band",
    )
    assert k_zero == "ble:vn:343/Mi Band"

    # LAN snapshot defaults is_self and is_gateway to trust_state="confirmed" unless marked suspicious.
    now_dt = datetime(2026, 12, 31, 4, 0, tzinfo=timezone.utc)
    fam = FamiliarityStore(path=tmp_path / "fam-lan.json")
    hosts = [
        LANHost(
            mac="aa:bb:cc:00:00:01",
            ip="192.168.1.1",
            vendor="RouterCo",
            hostname="router",
            bonjour_name=None,
            bonjour_services=(),
            first_seen=now_dt,
            last_seen=now_dt,
            is_gateway=True,
            is_self=False,
            is_randomised_mac=False,
        ),
        LANHost(
            mac="aa:bb:cc:00:00:20",
            ip="192.168.1.20",
            vendor="Apple, Inc.",
            hostname="my-mac",
            bonjour_name="my-mac",
            bonjour_services=(),
            first_seen=now_dt,
            last_seen=now_dt,
            is_gateway=False,
            is_self=True,
            is_randomised_mac=False,
        ),
        LANHost(
            mac="aa:bb:cc:00:00:55",
            ip="192.168.1.55",
            vendor=None,
            hostname="guest-box",
            bonjour_name=None,
            bonjour_services=(),
            first_seen=now_dt,
            last_seen=now_dt,
            is_gateway=False,
            is_self=False,
            is_randomised_mac=False,
        ),
    ]
    snap = build_lan_snapshot_payload(
        hosts,
        subnet="192.168.1.0/24",
        gateway_ip="192.168.1.1",
        ssid="HomeNet",
        familiarity=fam,
    )
    by_ip = {h["ip"]: h for h in snap["hosts"]}
    assert by_ip["192.168.1.1"]["trust_state"] == "confirmed"
    assert by_ip["192.168.1.20"]["trust_state"] == "confirmed"
    assert by_ip["192.168.1.20"]["is_self"] is True
    assert by_ip["192.168.1.55"].get("trust_state") in (None, "unconfirmed")

    # Explicit "suspicious" override MUST still win over auto-confirmed default.
    fam.set_trust_state("lan:aa:bb:cc:00:00:01", "suspicious", kind="lan")
    snap2 = build_lan_snapshot_payload(hosts, familiarity=fam)
    by_ip2 = {h["ip"]: h for h in snap2["hosts"]}
    assert by_ip2["192.168.1.1"]["trust_state"] == "suspicious"


def test_menubar_upgrade_helper_noops_cleanly_when_lock_free(tmp_path: Path) -> None:
    lock_file = tmp_path / "menubar.lock"
    lock_file.write_text("99999\n", encoding="utf-8")
    # Unheld flock returns immediately without invoking killall or raising.
    t0 = time.monotonic()
    _terminate_menubar_and_wait_lock_release(tmp_path, timeout=2.0)
    assert (time.monotonic() - t0) < 1.0


def test_command_poll_loop_ws_fastpath_bypasses_stalled_http_and_dedupes_cmd_id(
    tmp_path: Path,
) -> None:
    from diting.companion.runtime import command_poll_loop

    key = os.urandom(32)
    channel = "chFastPath1234567890"
    now_dt = datetime.now(timezone.utc)
    exp_iso = (now_dt + timedelta(minutes=2)).isoformat()
    dual_cmd_env = crypto.seal_command(
        key,
        channel=channel,
        seq=1,
        ts=now_dt.isoformat(),
        command={
            "cmd": "lan.refresh",
            "cmd_id": "dual-lan-1",
            "exp": exp_iso,
            "args": {},
        },
    )
    cam_cmd_env = crypto.seal_command(
        key,
        channel=channel,
        seq=2,
        ts=now_dt.isoformat(),
        command={
            "cmd": "camera.start",
            "cmd_id": "ws-fast-cam-1",
            "exp": exp_iso,
            "args": {"interval_s": 0.4, "width": 640, "height": 360, "quality": 0.5},
        },
    )

    # 1. Verify class-wide cmd_id deduplication across WS + HTTP dual-send + stalled bridge failover.
    http_posts: list[str] = []
    state0 = PairingState(
        version=4,
        channel=channel,
        key_b64=base64.urlsafe_b64encode(key).rstrip(b"=").decode("ascii"),
        relay_url="http://127.0.0.1:9",
        camera_enabled=True,
    )
    client0 = RelayClient(
        relay_url="http://127.0.0.1:9",
        channel=channel,
        token="tok-dedupe",
        transport=lambda url, h, b: (http_posts.append(url), 200)[1],
        get_transport=lambda url, h: json.dumps({"envelopes": [dual_cmd_env]}).encode("utf-8"),
    )
    sink0 = CompanionSink(state=state0, client=client0, policy=PushPolicy(), state_path=None)
    assert sink0.ingest_ws_command(dual_cmd_env) is True
    # Duplicate WS copy with same cmd_id -> rejected!
    assert sink0.ingest_ws_command(dual_cmd_env) is False
    assert len(sink0.drain_commands(ws_only=True)) == 1
    # Duplicate HTTP copy arriving later via poll_http_commands / drain_commands -> rejected!
    assert sink0.poll_http_commands() == 0
    assert sink0.drain_commands() == []

    # Stalled WsSessionBridge (attached to an inert event loop with no _outbound_pump)
    # MUST time out wait_timeout and fail over to HTTP post_media instead of dropping frames.
    stalled_loop = asyncio.new_event_loop()
    try:
        stalled_bridge = WsSessionBridge()
        stalled_bridge.attach(stalled_loop, asyncio.Event())
        assert stalled_bridge.send_json({"hello": 1}, wait_timeout=0.06) is False
        sink0.attach_ws_bridge(stalled_bridge)
        orig_send = stalled_bridge.send_json
        stalled_bridge.send_json = lambda obj, **kw: orig_send(  # type: ignore[method-assign]
            obj, replace_kind=kw.get("replace_kind"), wait_timeout=0.06,
        )
        assert sink0.send_frame({"seq": 1, "fmt": "jpeg", "w": 320, "h": 180, "b64": "QUJD"}) == 200
        assert any("/media" in u for u in http_posts)
    finally:
        stalled_loop.close()

    # 2. Verify command_poll_loop dispatches WS camera.start immediately (< 0.8s) even while
    # an in-flight HTTP GET /command poll is stalled in a 3.0s network tarpit!
    http_poll_entered = threading.Event()
    release_tarpit = threading.Event()
    stream_opened = threading.Event()
    opened_count = 0

    async def _run() -> None:
        nonlocal opened_count

        async def _dual_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                req_raw = await reader.readuntil(b"\r\n\r\n")
            except Exception:
                writer.close()
                return
            req_text = req_raw.decode("latin-1", errors="replace")
            first_line = req_text.split("\r\n", 1)[0]
            if "/ws" in first_line:
                ws_key = ""
                for line in req_text.split("\r\n"):
                    if line.lower().startswith("sec-websocket-key:"):
                        ws_key = line.split(":", 1)[1].strip()
                accept = base64.b64encode(
                    hashlib.sha1((ws_key + _WS_MAGIC).encode("ascii")).digest()
                ).decode("ascii")
                writer.write(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\n"
                        "Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                    ).encode("ascii")
                )
                await writer.drain()
                # Wait until the background HTTP /command poll is actively stuck in the tarpit!
                await asyncio.to_thread(http_poll_entered.wait, 2.5)
                writer.write(_encode_server_text_frame(json.dumps({
                    "kind": "command",
                    "envelope": cam_cmd_env,
                })))
                await writer.drain()
                await asyncio.to_thread(release_tarpit.wait, 4.0)
                writer.close()
                return

            if "GET " in first_line and "/command" in first_line:
                http_poll_entered.set()
                # Tarpit this HTTP GET for up to 3.0s, then return a duplicate of cam_cmd_env!
                await asyncio.to_thread(release_tarpit.wait, 3.0)
                body = json.dumps({"envelopes": [cam_cmd_env]}).encode("utf-8")
                writer.write(
                    (
                        "HTTP/1.1 200 OK\r\n"
                        "Content-Type: application/json\r\n"
                        f"Content-Length: {len(body)}\r\n"
                        "Connection: close\r\n\r\n"
                    ).encode("ascii")
                    + body
                )
                await writer.drain()
                writer.close()
                return

            body = b'{"ok":true}'
            writer.write(
                (
                    "HTTP/1.1 200 OK\r\n"
                    "Content-Type: application/json\r\n"
                    f"Content-Length: {len(body)}\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                + body
            )
            await writer.drain()
            writer.close()

        srv = await asyncio.start_server(_dual_server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        st_file = tmp_path / "diting-companion.json"
        st = PairingState(
            version=4,
            channel=channel,
            key_b64=base64.urlsafe_b64encode(key).rstrip(b"=").decode("ascii"),
            relay_url=base_url,
            camera_enabled=True,
        )
        st.save(st_file)
        # Default urllib transports -> uses_default_transport == True -> full WS + HTTP loop!
        live_client = RelayClient(relay_url=base_url, channel=channel, token="tok-live")
        live_sink = CompanionSink(state=st, client=live_client, policy=PushPolicy(), state_path=st_file)

        def _fake_open_stream(**kwargs: Any) -> Any:
            nonlocal opened_count
            opened_count += 1
            stream_opened.set()

            def _gen() -> Any:
                yield {"fmt": "jpeg", "w": 640, "h": 360, "b64": "QUJD"}
                time.sleep(0.5)

            return _FakeCamStream(_gen())

        loop_task = asyncio.create_task(
            command_poll_loop(
                live_sink,
                open_stream=_fake_open_stream,
                interval=0.5,
                enable_ws=True,
            )
        )
        try:
            assert await asyncio.to_thread(http_poll_entered.wait, 2.5), "HTTP fallback poll never started"
            t_ws = time.monotonic()
            assert await asyncio.to_thread(stream_opened.wait, 1.2), (
                "WS camera.start blocked behind stalled 3.0s HTTP /command tarpit!"
            )
            dispatch_s = time.monotonic() - t_ws
            assert dispatch_s < 1.2
            # Release the tarpit so the duplicate HTTP cam_cmd_env arrives; cmd_id dedupe
            # MUST prevent opening a second stream.
            release_tarpit.set()
            await asyncio.sleep(0.25)
            assert opened_count == 1
        finally:
            release_tarpit.set()
            loop_task.cancel()
            try:
                await loop_task
            except (asyncio.CancelledError, Exception):
                pass
            live_sink.close()
            srv.close()
            await srv.wait_closed()

    asyncio.run(_run())
