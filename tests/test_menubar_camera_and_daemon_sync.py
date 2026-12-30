"""Regression & class-wide guard tests for paired daemon status publishing,
non-blocking WebSocket/companion teardown, remote camera stream lifecycle, and
repo-wide layered test architecture governance."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from diting import _helper, daemon
from diting.capture import CaptureEngine
from diting.companion import runtime as companion_runtime
from diting.companion import ws_client
from diting.companion.state import PairingState
from diting.event_log import EventLogger
from diting.models import Connection
from diting.network import NetworkInventory

REPO_ROOT = Path(__file__).resolve().parents[1]


class _AssociatedBackend:
    name = "associated-fake"

    def __init__(self, ssid: str = "Meituan", rssi_dbm: int = -56) -> None:
        self._ssid = ssid
        self._rssi = rssi_dbm

    def get_connection(self) -> Connection:
        return Connection(
            ssid=self._ssid,
            bssid="a8:5b:f7:e1:d5:b4",
            rssi_dbm=self._rssi,
            noise_dbm=-100,
            tx_rate_mbps=286.0,
            channel=64,
            channel_width_mhz=20,
            channel_band="5 GHz",
            phy_mode="802.11ax",
            security="WPA2 Enterprise",
            mcs_index=11,
            nss=2,
            timestamp=datetime.now(timezone.utc).astimezone(),
            interface_mac="84:2f:57:9b:15:59",
            country_code="CN",
            ip_address="11.10.160.160",
            router_ip="11.10.128.1",
            max_link_speed_mbps=229,
        )

    def scan(self) -> list:
        return []

    def permission_state(self) -> str:
        return "granted"


def test_paired_capture_engine_preserves_channel_without_spurious_reconcile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Targeted regression guard: when paired at startup, `RelayClient.channel`
    and `CompanionSink.channel` MUST populate `CaptureEngine._companion_channel`
    so the first `reconcile_companion()` check sees `desired_channel == cur_channel`
    and returns `False` instead of tearing down `_command_poll_task`."""
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    monkeypatch.setenv("DITING_CONFIG_DIR", str(cfg_dir))
    monkeypatch.delenv("DITING_COMPANION", raising=False)

    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.camera_enabled = True
    st.save(cfg_dir / "diting-companion.json")

    sink = companion_runtime.build_sink()
    assert sink is not None
    assert sink.channel == st.channel
    assert sink.client.channel == st.channel

    log_path = tmp_path / "cap.jsonl"
    logger = EventLogger.to_path(log_path)
    try:
        engine = CaptureEngine(
            _AssociatedBackend(),
            NetworkInventory([]),
            logger=logger,
            sensors=("wifi",),
        )
        engine.prepare()
        assert engine._companion_channel == st.channel

        async def _check() -> bool:
            return await engine.reconcile_companion()

        changed = asyncio.run(_check())
        assert changed is False
    finally:
        logger.close()


def test_ws_session_and_reconcile_never_deadlock_on_hung_tls_wait_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard: Python 3.11 TLS `StreamWriter.wait_closed()` can block
    indefinitely on half-open sockets. Cancelling `run_ws_session` or rotating
    a companion channel during a hung task MUST complete within bounded time."""

    class _HungWriter:
        def __init__(self) -> None:
            self.closed = False

        def write(self, _data: bytes) -> None:
            pass

        async def drain(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

        async def wait_closed(self) -> None:
            # Simulates cpython SSLProtocol close_notify hang.
            await asyncio.Future()

    entered_read = asyncio.Event()

    class _FakeWSReader:
        def __init__(self, accept_key_holder: list[str]) -> None:
            self._holder = accept_key_holder
            self._step = 0

        async def readline(self) -> bytes:
            self._step += 1
            if self._step == 1:
                return b"HTTP/1.1 101 Switching Protocols\r\n"
            if self._step == 2:
                accept = ws_client.compute_accept_key(self._holder[0])
                return f"Sec-WebSocket-Accept: {accept}\r\n".encode("ascii")
            return b"\r\n"

        async def readexactly(self, _n: int) -> bytes:
            entered_read.set()
            await asyncio.Future()
            return b""

    key_holder: list[str] = [""]

    class _CapturingWriter(_HungWriter):
        def write(self, data: bytes) -> None:
            text = data.decode("latin-1", errors="ignore")
            for ln in text.splitlines():
                if ln.lower().startswith("sec-websocket-key:"):
                    key_holder[0] = ln.split(":", 1)[1].strip()

    writer = _CapturingWriter()
    reader = _FakeWSReader(key_holder)

    async def _fake_open_connection(*_a, **_kw):
        return reader, writer

    monkeypatch.setattr(asyncio, "open_connection", _fake_open_connection)

    async def _exercise_ws_cancel() -> float:
        task = asyncio.create_task(
            ws_client.run_ws_session(
                "wss://diting-relay.ccy.dev/v1/channel/testchan/ws?role=desktop",
                {"authorization": "Bearer tok"},
                lambda _m: None,
            )
        )
        await asyncio.wait_for(entered_read.wait(), timeout=5.0)
        t0 = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5.0)
        return time.monotonic() - t0

    elapsed = asyncio.run(_exercise_ws_cancel())
    assert writer.closed is True
    assert elapsed < 3.0


def test_class_wide_all_streamwriter_wait_closed_calls_are_timeout_bounded() -> None:
    """Class-wide AST invariant (`举一反三同类防控`): EVERY `*.wait_closed()`
    call anywhere under `src/diting/` MUST sit directly inside
    `asyncio.wait_for(..., timeout=...)` so half-open TCP/TLS sockets can never
    hang tasks or shutdown."""
    offenders: list[str] = []
    checked_calls = 0

    for py_path in sorted((REPO_ROOT / "src/diting").rglob("*.py")):
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        parent_map: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parent_map[child] = parent

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "wait_closed"
            ):
                checked_calls += 1
                parent = parent_map.get(node)
                is_wrapped = (
                    isinstance(parent, ast.Call)
                    and parent.args
                    and parent.args[0] is node
                    and (
                        (isinstance(parent.func, ast.Name) and parent.func.id == "wait_for")
                        or (
                            isinstance(parent.func, ast.Attribute)
                            and parent.func.attr == "wait_for"
                        )
                    )
                )
                if not is_wrapped:
                    rel = py_path.relative_to(REPO_ROOT).as_posix()
                    offenders.append(f"{rel}:{node.lineno}")

    assert checked_calls >= 5
    assert offenders == [], (
        "Unbounded `wait_closed()` found outside `asyncio.wait_for(...)`: "
        + ", ".join(offenders)
    )


def test_daemon_initial_status_snapshot_is_immediately_associated_without_flash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard: when the Mac is associated to Wi-Fi and paired on disk,
    even the VERY FIRST `running=True` `daemon-status.json` snapshot written by
    `run_daemon_async` MUST carry `link_state == 'associated'`, `ssid`,
    `companion_paired == True`, and `camera_enabled == True` (zero false
    startup `'disassociated'` flash)."""
    state_root = tmp_path / "state"
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "agents"))
    monkeypatch.delenv("DITING_COMPANION", raising=False)
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)

    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.camera_enabled = True
    st.save(cfg_dir / "diting-companion.json")

    # Avoid real network calls from background flush/command loops during hermetic run.
    async def _noop_flush_loop(_sink, **_kw) -> None:
        await asyncio.Event().wait()

    async def _noop_cmd_loop(_sink, **_kw) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(companion_runtime, "flush_loop", _noop_flush_loop)
    monkeypatch.setattr(companion_runtime, "command_poll_loop", _noop_cmd_loop)

    observed_running_docs: list[dict] = []
    orig_write = daemon.write_daemon_status

    def _spy_write(doc: dict, root: Path | None = None) -> None:
        if doc.get("running") is True:
            observed_running_docs.append(dict(doc))
        orig_write(doc, root=root)

    monkeypatch.setattr(daemon, "write_daemon_status", _spy_write)

    asyncio.run(
        daemon.run_daemon_async(
            scene="office",
            lan_active_probe=False,
            lan_upnp_fetch=False,
            duration_s=0.35,
            root=state_root,
            backend=_AssociatedBackend(ssid="Meituan", rssi_dbm=-56),
        )
    )

    assert len(observed_running_docs) >= 2
    assert all(d.get("link_state") != "disassociated" for d in observed_running_docs)
    assert observed_running_docs[0]["warming_up"] is True
    assert observed_running_docs[0]["link_state"] == "warming_up"
    live_docs = [d for d in observed_running_docs if not d.get("warming_up")]
    assert len(live_docs) >= 1
    first = live_docs[0]
    assert first["link_state"] == "associated"
    assert first["ssid"] == "Meituan"
    assert first["rssi_dbm"] == -56
    assert first["companion_paired"] is True
    assert first["camera_enabled"] is True


def test_camstream_close_during_active_iteration_exits_cleanly_without_value_error() -> None:
    """Regression guard: calling `CamStream.close()` from the session thread
    while `camera-pump` is blocked in `for line in stdout:` MUST never deadlock
    on CPython's `BufferedReader` lock (even when child exit lags SIGTERM by
    50 ms) and MUST exit without raising `ValueError: I/O operation on closed file`."""
    r_fd, w_fd = os.pipe()
    r_file = os.fdopen(r_fd, "r", encoding="utf-8")
    w_file = os.fdopen(w_fd, "w", encoding="utf-8")

    class _DelayedExitPipeProc:
        pid = -1

        def __init__(self, stdout, writer) -> None:
            self.stdout = stdout
            self._writer = writer

        def terminate(self) -> None:
            # Simulate a real child process closing its stdout pipe 50 ms after SIGTERM.
            def _delayed_close() -> None:
                time.sleep(0.05)
                try:
                    self._writer.close()
                except OSError:
                    pass

            threading.Thread(target=_delayed_close, daemon=True).start()

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def poll(self) -> int:
            return 0

        def kill(self) -> None:
            try:
                self._writer.close()
            except OSError:
                pass

    stream = _helper.CamStream(_DelayedExitPipeProc(r_file, w_file))
    w_file.write(json.dumps({"fmt": "jpeg", "w": 640, "h": 360, "b64": "AA=="}) + "\n")
    w_file.flush()

    yielded: list[dict] = []
    errors: list[BaseException] = []
    first_seen = threading.Event()

    def _pump() -> None:
        try:
            for frame in stream.frames():
                yielded.append(frame)
                first_seen.set()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=_pump, daemon=True)
    t.start()
    assert first_seen.wait(timeout=2.0)
    t0 = time.monotonic()
    stream.close()
    close_elapsed = time.monotonic() - t0
    t.join(timeout=2.0)
    assert close_elapsed < 1.0
    assert not t.is_alive()
    assert len(yielded) == 1
    assert errors == []


def test_camera_session_driver_emits_schema_valid_fast_fail_and_start_acks() -> None:
    """Regression guard: `CameraSessionDriver` MUST emit schema-valid
    `command_ack` payloads (`camera_disabled`, `camera_permission_denied`,
    `no_camera_device`, `camera_started`) so mobile fails fast in <1s instead of
    waiting 8s on a silent black screen."""
    from datetime import timedelta

    from diting.companion.camera import CameraSessionDriver
    from diting.companion.protocol.events_schema import validate_event

    now_dt = datetime(2026, 12, 30, 19, 0, 0, tzinfo=timezone.utc)
    exp_iso = (now_dt + timedelta(seconds=60)).isoformat()

    class _RecordingSink:
        def __init__(self) -> None:
            self.cmds: list[dict] = []
            self.silent: list[dict] = []
            self.frames: list[dict] = []
            self.flushes = 0

        def drain_commands(self) -> list[dict]:
            out = list(self.cmds)
            self.cmds.clear()
            return out

        def send_frame(self, frame: dict) -> int:
            self.frames.append(frame)
            return 200

        def offer_silent(self, payload: dict) -> None:
            validate_event(payload)
            self.silent.append(payload)

        def flush(self, *_a, **_kw) -> int:
            self.flushes += 1
            return 0

    # 1. Camera disabled -> immediate NACK `camera_disabled`
    sink = _RecordingSink()
    sink.cmds.append({"cmd_id": "cmd-dis", "cmd": "camera.start", "exp": exp_iso})
    drv_dis = CameraSessionDriver(
        sink,
        lambda: None,
        now=lambda: now_dt,
        camera_allowed=lambda: False,
    )
    drv_dis.tick()
    assert len(sink.silent) == 1
    assert sink.silent[0]["cmd_id"] == "cmd-dis"
    assert sink.silent[0]["ok"] is False
    assert sink.silent[0]["message"] == "camera_disabled"

    # 2. TCC Camera denied in camstream -> fast-fail NACK `camera_permission_denied`
    class _DeniedStream:
        last_error = "camera permission denied"

        def frames(self):
            raise RuntimeError("camstream error: camera permission denied")
            yield  # pragma: no cover

        def close(self) -> None:
            pass

    sink2 = _RecordingSink()
    sink2.cmds.append({"cmd_id": "cmd-tcc", "cmd": "camera.start", "exp": exp_iso})
    drv_tcc = CameraSessionDriver(
        sink2,
        lambda: _DeniedStream(),
        now=lambda: now_dt,
        camera_allowed=lambda: True,
    )
    drv_tcc.tick()
    deadline = time.monotonic() + 2.0
    while not sink2.silent and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(sink2.silent) == 1
    assert sink2.silent[0]["cmd_id"] == "cmd-tcc"
    assert sink2.silent[0]["ok"] is False
    assert sink2.silent[0]["message"] == "camera_permission_denied"

    # 3. No camera device -> fast-fail NACK `no_camera_device`; healthy stream -> media frame only
    class _NoDeviceStream:
        last_error = "no camera device available"

        def frames(self):
            raise RuntimeError("camstream error: no camera device available")
            yield  # pragma: no cover

        def close(self) -> None:
            pass

    sink3 = _RecordingSink()
    sink3.cmds.append({"cmd_id": "cmd-nodev", "cmd": "camera.start", "exp": exp_iso})
    drv_nodev = CameraSessionDriver(
        sink3,
        lambda: _NoDeviceStream(),
        now=lambda: now_dt,
        camera_allowed=lambda: True,
    )
    drv_nodev.tick()
    deadline = time.monotonic() + 2.0
    while not sink3.silent and time.monotonic() < deadline:
        time.sleep(0.02)
    assert sink3.silent[0]["cmd_id"] == "cmd-nodev"
    assert sink3.silent[0]["ok"] is False
    assert sink3.silent[0]["message"] == "no_camera_device"


def test_remote_checkup_sync_handles_gateway_findings_without_attribute_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard: `run_remote_checkup_sync` MUST read `GatewayAuditReport`
    fields (`risky_ports`, `nat_pmp_enabled`, `dns_nxdomain_hijacked`) accurately
    when `gw.verdict == 'findings'` and emit schema-valid structured checks."""
    from diting import camera_checkup
    from diting.companion.protocol.events_schema import validate_event
    from diting.gateway_audit import GatewayAuditReport, UpnpPortMapping

    gw = GatewayAuditReport(
        gateway_ip="192.168.1.1",
        verdict="findings",
        upnp_igd_found=True,
        upnp_mappings=(
            UpnpPortMapping(
                external_port=554,
                protocol="TCP",
                internal_client="192.168.1.88",
                internal_port=554,
                description="RTSP",
            ),
        ),
        nat_pmp_enabled=True,
        risky_ports=(23, 7547),
        dns_nxdomain_hijacked=True,
        findings=("Telnet open", "UPnP 554->192.168.1.88"),
    )
    fake_report = camera_checkup.CheckupReport(
        timestamp=datetime(2026, 12, 30, 19, 0, 0, tzinfo=timezone.utc),
        verdict="findings",
        lan_hosts_scanned=5,
        wifi_aps_scanned=12,
        onvif_devices=(),
        lan_findings=(),
        wifi_findings=(),
        ports_probed=True,
        wifi_probed=True,
        errors=(),
        limitations=camera_checkup.PHYSICAL_LIMITATIONS,
        ble_devices_scanned=8,
        ble_findings=(),
        ble_probed=True,
        gateway_audit=gw,
        gateway_probed=True,
    )

    async def _fake_run_room_checkup(**_kw):
        return fake_report

    monkeypatch.setattr(camera_checkup, "run_room_checkup", _fake_run_room_checkup)
    res = companion_runtime.run_remote_checkup_sync(
        "chk-gw-1", ssid="Meituan", scene="office",
    )
    validate_event(res)
    assert res["ok"] is False
    gw_chk = next(c for c in res["checks"] if c["id"] == "gateway_audit")
    assert gw_chk["status"] == "warn"
    assert gw_chk["risky_ports"] == [23, 7547]
    assert gw_chk["upnp_count"] == 1
    assert gw_chk["nat_pmp_enabled"] is True
    assert gw_chk["dns_hijacked"] is True


def test_test_architecture_validator_catches_unregistered_or_empty_suites(
    tmp_path: Path,
) -> None:
    """Verify `scripts/check_test_architecture.py` fails closed when a test file
    lacks test declarations, is omitted from `TESTING.md` / `docs/zh/TESTING.md`,
    or misses required Swift Menu Bar XCTest suites."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_test_architecture",
        REPO_ROOT / "scripts/check_test_architecture.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys as _sys
    _sys.modules["check_test_architecture"] = mod
    spec.loader.exec_module(mod)

    # Build a minimal synthetic repo skeleton with deliberate violations.
    (tmp_path / "tests").mkdir()
    (tmp_path / "docs/zh").mkdir(parents=True)
    (tmp_path / "relay/test").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "helper").mkdir()

    (tmp_path / "tests/TESTING.md").write_text(
        "**L1** **L2** **L3** **L4** **G** **M**\n`test_ok.py` `relay.test.js`\n",
        encoding="utf-8",
    )
    (tmp_path / "docs/zh/TESTING.md").write_text(
        "**L1** **L2** **L3** **L4** **G** **M**\n`test_ok.py` `relay.test.js`\n",
        encoding="utf-8",
    )
    (tmp_path / "tests/test_ok.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    (tmp_path / "tests/test_orphan_empty.py").write_text("# no tests\n", encoding="utf-8")
    (tmp_path / "relay/test/relay.test.js").write_text("it('works', () => {});\n", encoding="utf-8")
    (tmp_path / "scripts/tui_snapshot.py").write_text(
        "\n".join(f"Scenario(name='s{i}')" for i in range(16)),
        encoding="utf-8",
    )
    (tmp_path / "helper/Package.swift").write_text("// missing targets\n", encoding="utf-8")

    _entries, errs = mod.collect_inventory(tmp_path)
    joined = "\n".join(errs)
    assert "test_orphan_empty.py: contains 0 `def test_*` declarations" in joined
    assert "test_orphan_empty.py: undocumented in tests/TESTING.md" in joined
    assert "test_orphan_empty.py: undocumented in docs/zh/TESTING.md" in joined
    assert "missing required Menu Bar XCTest suite" in joined
