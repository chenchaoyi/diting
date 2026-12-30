"""Desktop remote-camera session driver.

Drives a camera session from the phone's sealed commands: drain
`camera.start` / `camera.keepalive` / `camera.stop`, and while a session is
open, run a live camera *stream* (the helper's `camstream` — camera opens
once, warms up once) and forward each frame sealed over the media plane.
Streaming avoids the per-frame cold-start of one-shot `camsnap`, so the phone
sees a smooth preview.

Fail-safe: a session with no keepalive within the liveness timeout
auto-stops, so a vanished phone (killed / backgrounded / offline) cannot
hold the camera open. Replay-safe: each command's `cmd_id` is single-use
and its `exp` must be in the future.

`tick()` (commands + liveness) is pure and synchronous — the async loop in
``runtime.py`` drives it off the event loop via ``asyncio.to_thread`` — while
frame forwarding runs on a daemon pump thread started/stopped by the session.
"""

from __future__ import annotations

import inspect
import logging
import threading
from datetime import datetime
from typing import Any, Callable, Protocol

from .protocol.messages import CONTROL_COMMANDS, FEEDBACK_COMMANDS

log = logging.getLogger(__name__)

_DISPATCHABLE_COMMANDS = FEEDBACK_COMMANDS | CONTROL_COMMANDS

# The desktop stops an unattended session after this long without a
# keepalive/stop; the phone beats well inside it.
LIVENESS_TIMEOUT_S = 30.0

# Safe clamp bounds for phone-supplied `camera.start.args`.
_MIN_INTERVAL_S, _MAX_INTERVAL_S = 0.1, 10.0
_MIN_WIDTH, _MAX_WIDTH = 160, 1920
_MIN_HEIGHT, _MAX_HEIGHT = 120, 1080
_MIN_QUALITY, _MAX_QUALITY = 0.1, 0.95


class _Sink(Protocol):
    def drain_commands(self) -> list[dict[str, Any]]: ...
    def send_frame(self, frame: dict[str, Any]) -> int: ...


class _Stream(Protocol):
    def frames(self): ...
    def close(self) -> None: ...


# open_stream(**kwargs) -> a live camera stream, or None when the camera can't
# be opened (missing/old helper, TCC denied). Zero-arg callables remain
# supported for tests.
OpenStream = Callable[..., "_Stream | None"]


def _clamp_start_args(raw: object) -> dict[str, Any]:
    """Extract and clamp valid optional camera.start.args."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    iv = raw.get("interval_s")
    if isinstance(iv, (int, float)) and not isinstance(iv, bool):
        out["interval_s"] = max(_MIN_INTERVAL_S, min(_MAX_INTERVAL_S, float(iv)))
    w = raw.get("width")
    if isinstance(w, int) and not isinstance(w, bool):
        out["width"] = max(_MIN_WIDTH, min(_MAX_WIDTH, w))
    h = raw.get("height")
    if isinstance(h, int) and not isinstance(h, bool):
        out["height"] = max(_MIN_HEIGHT, min(_MAX_HEIGHT, h))
    q = raw.get("quality")
    if isinstance(q, (int, float)) and not isinstance(q, bool):
        out["quality"] = max(_MIN_QUALITY, min(_MAX_QUALITY, float(q)))
    return out


def _accepts_kwargs(fn: Callable[..., Any]) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for p in sig.parameters.values():
        if p.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if p.kind in (
            inspect.Parameter.KEYWORD_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            return True
    return False


def _parse_exp(exp: object) -> datetime | None:
    """Parse an ISO-8601 expiry with a numeric offset; None if malformed or
    naive (a tz-naive expiry can't be compared safely, so treat as stale)."""
    if not isinstance(exp, str):
        return None
    try:
        parsed = datetime.fromisoformat(exp)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


class CameraSessionDriver:
    def __init__(
        self,
        sink: _Sink,
        open_stream: OpenStream,
        *,
        now: Callable[[], datetime] | None = None,
        liveness_timeout: float = LIVENESS_TIMEOUT_S,
        on_command: Callable[[dict[str, Any]], None] | None = None,
        camera_allowed: Callable[[], bool] | None = None,
    ) -> None:
        self._sink = sink
        self._open_stream = open_stream
        self._now = now or (lambda: datetime.now().astimezone())
        self._liveness_timeout = liveness_timeout
        self._on_command = on_command
        self._camera_allowed = camera_allowed
        self._lock = threading.RLock()
        self._active = False
        self._last_seen: datetime | None = None
        self._seen_ids: dict[str, datetime] = {}
        self._frame_seq = 0
        self._active_args: dict[str, Any] = {}
        self._stream: _Stream | None = None
        self._pump: threading.Thread | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def frame_seq(self) -> int:
        with self._lock:
            return self._frame_seq

    def tick(self) -> None:
        """One driver step: apply pending commands and honour the liveness
        timeout. Frame forwarding happens on the pump thread, not here.

        Feedback and v4 control callbacks execute AFTER releasing ``self._lock``
        so slow probes (``lan.port_scan``, ``checkup.run``) never stall live
        camera frame pumping or ``camera.stop``.
        """
        now = self._now()
        cmds = self._sink.drain_commands()
        pending_callbacks: list[dict[str, Any]] = []
        pending_acks: list[tuple[str, bool, str]] = []
        with self._lock:
            for cmd in cmds:
                if self._handle_locked(cmd, now, pending_acks=pending_acks):
                    pending_callbacks.append(cmd)
            if (
                self._active
                and self._last_seen is not None
                and (now - self._last_seen).total_seconds() > self._liveness_timeout
            ):
                self._stop("liveness timeout")
        for ack_cmd_id, ack_ok, ack_reason in pending_acks:
            self._emit_camera_ack(cmd_id=ack_cmd_id, ok=ack_ok, reason=ack_reason)
        if pending_callbacks and self._on_command is not None:
            for cmd in pending_callbacks:
                try:
                    self._on_command(cmd)
                except Exception:  # noqa: BLE001 — command handler failure must not break poll loop
                    log.warning(
                        "companion command handler failed for %s",
                        cmd.get("cmd"),
                        exc_info=True,
                    )

    def stop(self, reason: str = "shutdown") -> None:
        """Idempotently stop any active camera session and reap its pump."""
        pump: threading.Thread | None = None
        with self._lock:
            if not self._active and self._stream is None:
                return
            pump = self._pump
            self._stop(reason)
        if pump is not None and pump is not threading.current_thread():
            pump.join(timeout=2.0)

    def _emit_audit(self, *, phase: str, frames: int | None = None, reason: str | None = None) -> None:
        offer_audit = getattr(self._sink, "offer_audit", None)
        if not callable(offer_audit):
            return
        detail: dict[str, Any] = {"phase": phase}
        if frames is not None:
            detail["frames"] = frames
        if reason is not None:
            detail["reason"] = reason
        payload: dict[str, Any] = {
            "ts": self._now().isoformat(),
            "type": "insight",
            "code": "camera_session",
            "severity": "note",
            "detail": detail,
        }
        try:
            offer_audit(payload)
        except Exception:  # noqa: BLE001 — audit failure must never break session control
            log.warning("remote-camera: failed to emit audit event", exc_info=True)

    def _emit_camera_ack(self, *, cmd_id: str, ok: bool, reason: str) -> None:
        offer_silent = getattr(self._sink, "offer_silent", None)
        if not callable(offer_silent):
            return
        payload: dict[str, Any] = {
            "ts": self._now().isoformat(),
            "type": "command_ack",
            "cmd_id": cmd_id,
            "cmd": "camera.start",
            "ok": bool(ok),
            "message": reason,
            "detail": {"reason": reason},
        }
        try:
            offer_silent(payload)
            flush = getattr(self._sink, "flush", None)
            if callable(flush):
                try:
                    flush(16, deadline_s=2.0)
                except TypeError:
                    flush(16)
        except Exception:  # noqa: BLE001
            log.warning("remote-camera: failed to emit command_ack", exc_info=True)

    @staticmethod
    def _classify_stream_error(stream: Any, exc: BaseException | None = None) -> str:
        raw = str(getattr(stream, "last_error", "") or "")
        if not raw and exc is not None:
            raw = str(exc)
        low = raw.lower()
        if any(tok in low for tok in ("denied", "restricted", "not_determined", "permission", "unauthorized")):
            return "camera_permission_denied"
        if any(tok in low for tok in ("no camera", "no default", "not found", "no video", "unavailable")):
            return "no_camera_device"
        return "camera_open_failed"

    def _handle(self, cmd: dict[str, Any], now: datetime) -> None:
        dispatch = False
        pending_acks: list[tuple[str, bool, str]] = []
        with self._lock:
            dispatch = self._handle_locked(cmd, now, pending_acks=pending_acks)
        for ack_cmd_id, ack_ok, ack_reason in pending_acks:
            self._emit_camera_ack(cmd_id=ack_cmd_id, ok=ack_ok, reason=ack_reason)
        if dispatch and self._on_command is not None:
            try:
                self._on_command(cmd)
            except Exception:  # noqa: BLE001 — command handler failure must not break poll loop
                log.warning(
                    "companion command handler failed for %s",
                    cmd.get("cmd"),
                    exc_info=True,
                )

    def _handle_locked(
        self,
        cmd: dict[str, Any],
        now: datetime,
        *,
        pending_acks: list[tuple[str, bool, str]] | None = None,
    ) -> bool:
        # Evict expired command IDs so long-running daemons stay bounded.
        if self._seen_ids:
            expired = [cid for cid, seen_exp in self._seen_ids.items() if seen_exp < now]
            for cid in expired:
                del self._seen_ids[cid]
        cmd_id = cmd.get("cmd_id")
        name = cmd.get("cmd")
        if not isinstance(cmd_id, str) or cmd_id in self._seen_ids:
            return False  # malformed / replayed — ignore
        exp = _parse_exp(cmd.get("exp"))
        if exp is None or exp < now:
            return False  # stale / unparseable — ignore
        self._seen_ids[cmd_id] = exp
        if name in _DISPATCHABLE_COMMANDS:
            return True
        if name == "camera.start":
            if self._camera_allowed is not None and not self._camera_allowed():
                if pending_acks is not None:
                    pending_acks.append((cmd_id, False, "camera_disabled"))
                return False
            start_args = _clamp_start_args(cmd.get("args"))
            pump_alive = self._pump is not None and self._pump.is_alive()
            if self._active and pump_alive and start_args == self._active_args:
                self._last_seen = now
            else:
                old_pump: threading.Thread | None = None
                if self._active:
                    old_pump = self._pump
                    self._stop(
                        "preset changed" if pump_alive else "stream ended"
                    )
                if old_pump is not None and old_pump is not threading.current_thread():
                    old_pump.join(timeout=1.5)
                if not self._start(now, start_args, start_cmd_id=cmd_id):
                    if pending_acks is not None:
                        pending_acks.append((cmd_id, False, "camera_open_failed"))
        elif name == "camera.keepalive":
            if self._active:
                self._last_seen = now
        elif name == "camera.stop":
            if self._active:
                self._stop("stop command")
        return False

    def _start(
        self,
        now: datetime,
        start_args: dict[str, Any],
        *,
        start_cmd_id: str | None = None,
    ) -> bool:
        if start_args and _accepts_kwargs(self._open_stream):
            stream = self._open_stream(**start_args)
        else:
            stream = self._open_stream()
        if stream is None:
            log.warning("remote-camera: cannot open the camera stream — session not started")
            return False
        self._active = True
        self._last_seen = now
        self._frame_seq = 0
        self._active_args = dict(start_args)
        self._stream = stream
        self._pump = threading.Thread(
            target=self._run_pump,
            args=(stream, start_cmd_id),
            name="camera-pump",
            daemon=True,
        )
        self._pump.start()
        self._emit_audit(phase="started")
        log.info("remote-camera session started")
        return True

    def _run_pump(self, stream: _Stream, start_cmd_id: str | None = None) -> None:
        """Forward streamed frames to the media plane until the session stops
        (the stream is closed → its frame iterator ends). Always cleans up
        session state on premature EOF or error so the driver never wedges."""
        stop_reason: str | None = None
        got_frame = False
        caught_exc: BaseException | None = None
        try:
            for frame in stream.frames():
                with self._lock:
                    if not self._active or self._stream is not stream:
                        break
                    self._frame_seq += 1
                    seq = self._frame_seq
                got_frame = True
                status = self._sink.send_frame({**frame, "seq": seq})
                if status in (401, 403):
                    stop_reason = "auth rejected"
                    break
        except Exception as exc:  # noqa: BLE001 — a pump error must not crash the daemon
            caught_exc = exc
            stop_reason = "stream error"
            log.warning("remote-camera pump ended on error", exc_info=True)
        finally:
            should_cleanup = False
            frames = 0
            proc = getattr(stream, "_proc", None)
            subprocess_exited = proc is not None and proc.poll() is not None
            with self._lock:
                if (
                    self._stream is stream
                    and self._active
                    and (
                        stop_reason is not None
                        or self._frame_seq == 0
                        or subprocess_exited
                    )
                ):
                    should_cleanup = True
                    self._active = False
                    self._stream = None
                    self._pump = None
                    frames = self._frame_seq
                    stop_reason = stop_reason or "stream ended"
            if should_cleanup:
                if not got_frame and start_cmd_id and frames == 0:
                    err_code = self._classify_stream_error(stream, caught_exc)
                    self._emit_camera_ack(
                        cmd_id=start_cmd_id, ok=False, reason=err_code,
                    )
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
                self._emit_audit(phase="stopped", frames=frames, reason=stop_reason)
                log.info(
                    "remote-camera session stopped (%s) after %d frames",
                    stop_reason,
                    frames,
                )

    def _stop(self, reason: str) -> None:
        was_active = self._active
        self._active = False
        frames = self._frame_seq
        stream, self._stream = self._stream, None
        self._pump = None
        if stream is not None:
            stream.close()  # ends the pump's frame iterator
        if was_active:
            self._emit_audit(phase="stopped", frames=frames, reason=reason)
        log.info(
            "remote-camera session stopped (%s) after %d frames",
            reason,
            frames,
        )
