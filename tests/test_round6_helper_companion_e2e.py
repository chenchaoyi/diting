"""Round 6 regression tests: helper LaunchServices exit-code propagation,
CamStream premature EOF/error cleanup, camsnap process-group timeout & 38s
enable_camera window, TUI revoked/unpaired companion detachment, and
camera_checkup Wi-Fi scan error propagation."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from diting import _helper, camera_checkup
from diting.companion import camera, relay_client, runtime
from diting.companion.push_policy import PushPolicy
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState
from diting.tui import app as tui_app


def test_helper_associate_prefers_json_code_even_when_open_exits_zero(monkeypatch):
    # LaunchServices `open -W` exits 0 even on inner errors; associate() must
    # still surface the structured JSON error code rather than "unknown".
    for code in ("cancelled", "auth_failed", "enterprise_unsupported", "ssid_not_found"):
        payload = json.dumps({"ok": False, "code": code, "error": f"err-{code}"}).encode()
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, _p=payload, **kw: SimpleNamespace(returncode=0, stdout=_p, stderr=b""),
        )
        res = _helper.associate("/fake/bin", "TestNet")
        assert res.ok is False
        assert res.error_code == code
        assert res.error_message == f"err-{code}"


def test_helper_scan_and_connection_surface_json_error_when_returncode_zero(monkeypatch):
    err_json = json.dumps({"error": "no Wi-Fi interface"}).encode()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=err_json, stderr=b""),
    )
    nets, meta, err = _helper.scan_with_error("/fake/bin")
    assert nets == []
    assert meta == {}
    assert err is not None and "no Wi-Fi interface" in err
    assert _helper.connection_identity("/fake/bin") == {}


def test_camstream_raises_on_error_json_or_unexpected_exit_and_driver_cleans_up():
    class _ErrProc:
        def __init__(self, lines, rc=3):
            self.stdout = iter(lines)
            self._rc = rc
            self.closed = False

        def poll(self):
            return self._rc

        def terminate(self):
            self.closed = True

        def wait(self, timeout=None):
            return self._rc

        def kill(self):
            self.closed = True

    s1 = _helper.CamStream(_ErrProc(['{"error":"camera permission denied"}\n'], rc=3))
    with pytest.raises(RuntimeError, match="camera permission denied"):
        list(s1.frames())

    s2 = _helper.CamStream(_ErrProc([], rc=2))
    with pytest.raises(RuntimeError, match="exited unexpectedly"):
        list(s2.frames())

    # Driver must clean up `_active = False` and emit `stopped` when a stream
    # yields 0 frames and hits premature EOF (no wedged `_active` state).
    audits: list[dict] = []
    closed = {"n": 0}

    class _ZeroFrameStream:
        def frames(self):
            return iter(())

        def close(self):
            closed["n"] += 1

    class _FakeSink:
        def drain_commands(self):
            return [{"cmd": "camera.start", "cmd_id": "c1", "exp": "2099-01-01T00:00:00Z"}]

        def send_frame(self, frame):
            return 200

        def offer_audit(self, ev):
            audits.append(ev)

        def is_unpaired(self):
            return False

    drv = camera.CameraSessionDriver(
        _FakeSink(),
        lambda **_kw: _ZeroFrameStream(),
        now=lambda: datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc),
    )
    drv.tick()
    for _ in range(50):
        if not drv.active:
            break
        time.sleep(0.01)
    assert drv.active is False
    assert closed["n"] >= 1
    assert any(a.get("detail", {}).get("phase") == "stopped" for a in audits)


def test_camsnap_kills_process_group_on_timeout_and_enable_camera_uses_38s(monkeypatch):
    seen_popen: dict = {}
    killed: list[tuple[int, int]] = []

    class _SlowProc:
        pid = 51515
        returncode = -15

        def communicate(self, timeout=None):
            if timeout == 5.0:
                raise subprocess.TimeoutExpired(cmd="camsnap", timeout=5.0)
            return b"", b""

        def terminate(self):
            pass

        def kill(self):
            pass

    def fake_popen(args, **kw):
        seen_popen.update(kw)
        return _SlowProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: killed.append((pgid, sig)))

    frame, status = _helper.camsnap("/fake/bin", timeout=5.0)
    assert frame is None
    assert status == "error"
    assert seen_popen.get("start_new_session") is True
    assert (51515, signal.SIGTERM) in killed

    # enable_camera() must pass timeout >= 36s to accommodate Swift's 30s TCC prompt.
    captured_timeout: dict = {}
    st = PairingState.generate("https://relay.example")
    monkeypatch.setattr("diting.companion.state.load_state", lambda _p=None: st)
    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/bin")

    def spy_camsnap(binary, **kw):
        captured_timeout.update(kw)
        return None, "denied"

    monkeypatch.setattr(_helper, "camsnap", spy_camsnap)
    ok, st_code, _frame = runtime.enable_camera()
    assert ok is False
    assert st_code == "denied"
    assert captured_timeout.get("timeout", 0) >= 36.0


def test_relay_client_and_sink_stop_polling_when_revoked_or_unpaired():
    calls = {"n": 0}

    def fake_get(_url, _headers):
        calls["n"] += 1
        return '{"envelopes":[]}'

    client = relay_client.RelayClient(
        "https://relay.example", "ch1", "tok1", get_transport=fake_get,
    )
    client._auth_rejected = True
    assert client.poll_commands() == []
    assert calls["n"] == 0

    st = PairingState.generate("https://relay.example")
    sink = CompanionSink(st, client=client, policy=PushPolicy())
    sink._unpaired = True
    assert sink.drain_commands() == []


def test_tui_companion_detaches_on_403_revocation():
    detached: list[object] = []

    fake_sink = SimpleNamespace(
        is_unpaired=lambda: False,
        refresh_camera_enabled=lambda: True,
        client=SimpleNamespace(pending=0, auth_rejected=True),
    )
    app_stub = SimpleNamespace(
        _companion_sink=fake_sink,
        _companion_flush_inflight=False,
        _camera_tick_inflight=False,
        is_mounted=True,
        _is_companion_revoked=lambda s: tui_app.DitingApp._is_companion_revoked(app_stub, s),
        _apply_companion_sink=lambda s: detached.append(s),
        _build_subtitle=lambda: "",
    )
    asyncio.run(tui_app.DitingApp._companion_flush(app_stub))
    assert detached == [None]

    detached.clear()
    asyncio.run(tui_app.DitingApp._companion_camera_tick(app_stub))
    assert detached == [None]


def test_camera_checkup_collect_wifi_aps_propagates_scan_error(monkeypatch):
    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/bin")
    monkeypatch.setattr(
        _helper,
        "scan_with_error",
        lambda _b: ([], {}, "diting-tianer scan failed: no Wi-Fi interface"),
    )
    aps, err = camera_checkup._collect_wifi_aps()
    assert aps == []
    assert err is not None and "no Wi-Fi interface" in err
