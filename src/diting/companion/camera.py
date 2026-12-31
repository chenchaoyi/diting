"""Desktop remote-camera session driver.

Drives a camera session from the phone's sealed commands: drain
`camera.start` / `camera.keepalive` / `camera.stop`, and while a session is
open, run a live camera *stream* (the helper's `camstream` — camera opens
once, warms up once) and forward each frame sealed over the media plane using
a 1-slot latest-frame mailbox (never building multi-second pipe lag on slow
uplinks) and closed-loop Adaptive Bitrate (ABR) downshifting when frame sends
exceed `ABR_SLOW_SEND_THRESHOLD_S`.

Fail-safe: a session with no keepalive within the liveness timeout
auto-stops, so a vanished phone (killed / backgrounded / offline) cannot
hold the camera open. Replay-safe: each command's `cmd_id` is single-use
and its `exp` must be in the future.
"""

from __future__ import annotations

import inspect
import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Protocol

from .protocol.messages import CONTROL_COMMANDS, FEEDBACK_COMMANDS

log = logging.getLogger(__name__)

_DISPATCHABLE_COMMANDS = FEEDBACK_COMMANDS | CONTROL_COMMANDS

LIVENESS_TIMEOUT_S = 30.0
ABR_SLOW_SEND_THRESHOLD_S = 1.1
ABR_DOWNSHIFT_AFTER_CONSEC = 2
ABR_LOW_WIDTH = 480
ABR_LOW_HEIGHT = 270
ABR_LOW_QUALITY = 0.38
ABR_LOW_MIN_INTERVAL_S = 0.5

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
    """Parse an ISO-8601 expiry with a numeric offset; None if malformed or naive."""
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
        monotonic: Callable[[], float] = time.monotonic,
        liveness_timeout: float = LIVENESS_TIMEOUT_S,
        abr_slow_threshold_s: float = ABR_SLOW_SEND_THRESHOLD_S,
        on_command: Callable[[dict[str, Any]], None] | None = None,
        camera_allowed: Callable[[], bool] | None = None,
    ) -> None:
        self._sink = sink
        self._open_stream = open_stream
        self._now = now or (lambda: datetime.now().astimezone())
        self._monotonic = monotonic
        self._liveness_timeout = liveness_timeout
        self._abr_slow_threshold_s = abr_slow_threshold_s
        self._on_command = on_command
        self._camera_allowed = camera_allowed
        self._lock = threading.RLock()
        self._active = False
        self._last_seen: datetime | None = None
        self._seen_ids: dict[str, datetime] = {}
        self._frame_seq = 0
        self._requested_args: dict[str, Any] = {}
        self._active_args: dict[str, Any] = {}
        self._abr_downshifted = False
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

    def tick(self, *, ws_only: bool = False) -> None:
        """One driver step: apply pending commands and honour the liveness timeout."""
        now = self._now()
        if ws_only:
            try:
                cmds = self._sink.drain_commands(ws_only=True)
            except TypeError:
                cmds = self._sink.drain_commands()
        else:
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
                except Exception:  # noqa: BLE001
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
        except Exception:  # noqa: BLE001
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
            except Exception:  # noqa: BLE001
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
        if self._seen_ids:
            expired = [cid for cid, seen_exp in self._seen_ids.items() if seen_exp < now]
            for cid in expired:
                del self._seen_ids[cid]
        cmd_id = cmd.get("cmd_id")
        name = cmd.get("cmd")
        if not isinstance(cmd_id, str) or cmd_id in self._seen_ids:
            return False
        exp = _parse_exp(cmd.get("exp"))
        if exp is None or exp < now:
            return False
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
            if (
                self._active
                and pump_alive
                and (start_args == self._active_args or start_args == self._requested_args)
            ):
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
            elif isinstance(cmd.get("args"), dict):
                # Self-healing recovery: if the initial `camera.start` was lost
                # or arrived before daemon hot-reload, a keepalive carrying
                # `args` transparently boots the stream when camera is enabled.
                if self._camera_allowed is None or self._camera_allowed():
                    recover_args = _clamp_start_args(cmd.get("args"))
                    self._start(now, recover_args, start_cmd_id=cmd_id)
        elif name == "camera.stop":
            if self._active:
                self._stop("stop command")
        return False

    def _open_with_args(self, args: dict[str, Any]) -> _Stream | None:
        if args and _accepts_kwargs(self._open_stream):
            return self._open_stream(**args)
        return self._open_stream()

    def _start(
        self,
        now: datetime,
        start_args: dict[str, Any],
        *,
        start_cmd_id: str | None = None,
    ) -> bool:
        stream = self._open_with_args(start_args)
        if stream is None:
            log.warning("remote-camera: cannot open the camera stream — session not started")
            return False
        self._active = True
        self._last_seen = now
        self._frame_seq = 0
        self._requested_args = dict(start_args)
        self._active_args = dict(start_args)
        self._abr_downshifted = False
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

    def _maybe_abr_downshift(self, current_stream: _Stream) -> _Stream | None:
        """Hot-swap `camstream` to a compact 480x270 low-bitrate profile while
        preserving session continuity and `_frame_seq` when uploads are slow."""
        if not _accepts_kwargs(self._open_stream):
            return None
        with self._lock:
            if (
                not self._active
                or self._stream is not current_stream
                or self._abr_downshifted
            ):
                return None
            cur_w = int(self._active_args.get("width", 960))
            if cur_w <= ABR_LOW_WIDTH:
                self._abr_downshifted = True
                return None
            cur_iv = float(self._active_args.get("interval_s", 0.35))
            low_args = {
                "width": ABR_LOW_WIDTH,
                "height": ABR_LOW_HEIGHT,
                "quality": min(
                    float(self._active_args.get("quality", ABR_LOW_QUALITY)),
                    ABR_LOW_QUALITY,
                ),
                "interval_s": max(cur_iv, ABR_LOW_MIN_INTERVAL_S),
            }
        next_stream = self._open_with_args(low_args)
        if next_stream is None:
            return None
        with self._lock:
            if not self._active or self._stream is not current_stream:
                try:
                    next_stream.close()
                except Exception:
                    pass
                return None
            self._stream = next_stream
            self._active_args = low_args
            self._abr_downshifted = True
        try:
            current_stream.close()
        except Exception:
            pass
        log.info("remote-camera: ABR downshifted stream to %dx%d", ABR_LOW_WIDTH, ABR_LOW_HEIGHT)
        return next_stream

    def _pump_single_stream(
        self,
        stream: _Stream,
    ) -> tuple[bool, int, str | None, BaseException | None, bool]:
        """Drain `stream.frames()` via a 1-slot latest-frame mailbox.

        Returns `(got_frame, slow_streak, stop_reason, caught_exc, request_abr_downshift)`.
        When `send_frame` is blocked on slow network I/O (`sender_busy == True`),
        incoming frames overwrite `slot[0]` immediately so stale frames never
        accumulate; when `send_frame` is idle/fast, frames wait briefly for
        pickup so finite in-memory test streams deliver all frames in order.
        """
        cond = threading.Condition()
        slot: list[dict[str, Any] | None] = [None]
        reader_done = False
        reader_exc: list[BaseException | None] = [None]
        sender_busy = False
        send_started_mono: list[float] = [0.0]
        abort_reader = False

        def _reader() -> None:
            nonlocal reader_done
            try:
                for frame in stream.frames():
                    with cond:
                        while (
                            slot[0] is not None
                            and not sender_busy
                            and not abort_reader
                            and self._active
                            and self._stream is stream
                        ):
                            # Sender has not popped the previous frame yet (pure
                            # OS thread-scheduling delay, not slow network I/O).
                            cond.wait(timeout=0.25)
                        if (
                            slot[0] is not None
                            and sender_busy
                            and not abort_reader
                            and self._active
                            and self._stream is stream
                        ):
                            # Grace window (140ms) distinguishes instant
                            # in-memory sinks from blocking network I/O.
                            rem = 0.14 - max(0.0, self._monotonic() - send_started_mono[0])
                            if rem > 0:
                                cond.wait_for(
                                    lambda: slot[0] is None or abort_reader or not self._active,
                                    timeout=rem,
                                )
                        if abort_reader or not self._active or self._stream is not stream:
                            break
                        # 1-slot latest-frame overwrite when sender is blocked on slow I/O.
                        slot[0] = frame
                        cond.notify_all()
            except BaseException as exc:  # noqa: BLE001
                with cond:
                    reader_exc[0] = exc
            finally:
                with cond:
                    reader_done = True
                    cond.notify_all()

        r_thread = threading.Thread(
            target=_reader, name="camera-pipe-drainer", daemon=True,
        )
        r_thread.start()

        got_frame = False
        slow_streak = 0
        stop_reason: str | None = None
        want_downshift = False
        try:
            while True:
                with cond:
                    cond.wait_for(
                        lambda: slot[0] is not None or reader_done or not self._active or self._stream is not stream,
                        timeout=0.5,
                    )
                    if not self._active or self._stream is not stream:
                        abort_reader = True
                        cond.notify_all()
                        break
                    frame = slot[0]
                    if frame is None:
                        if reader_done:
                            break
                        continue
                    slot[0] = None
                    cond.notify_all()

                with self._lock:
                    if not self._active or self._stream is not stream:
                        with cond:
                            abort_reader = True
                            cond.notify_all()
                        break
                    self._frame_seq += 1
                    seq = self._frame_seq

                got_frame = True
                t0 = self._monotonic()
                with cond:
                    sender_busy = True
                    send_started_mono[0] = t0
                try:
                    status = self._sink.send_frame({**frame, "seq": seq})
                finally:
                    dt_s = max(0.0, self._monotonic() - t0)
                    with cond:
                        sender_busy = False
                        cond.notify_all()

                if status in (401, 403):
                    stop_reason = "auth rejected"
                    with cond:
                        abort_reader = True
                        cond.notify_all()
                    break

                if status == 0 or dt_s >= self._abr_slow_threshold_s:
                    slow_streak += 1
                    with self._lock:
                        can_downshift = (
                            not self._abr_downshifted
                            and int(self._active_args.get("width", 960)) > ABR_LOW_WIDTH
                        )
                    if can_downshift and slow_streak >= ABR_DOWNSHIFT_AFTER_CONSEC:
                        want_downshift = True
                        with cond:
                            abort_reader = True
                            cond.notify_all()
                        break
                else:
                    slow_streak = 0
        finally:
            with cond:
                abort_reader = True
                cond.notify_all()
            r_thread.join(timeout=0.5)

        caught = reader_exc[0]
        if caught is not None and stop_reason is None and not want_downshift:
            stop_reason = "stream error"
            log.warning("remote-camera pump ended on error: %s", caught)
        return got_frame, slow_streak, stop_reason, caught, want_downshift

    def _run_pump(self, stream: _Stream, start_cmd_id: str | None = None) -> None:
        """Forward streamed frames to the media plane until the session stops."""
        cur_stream = stream
        any_frame = False
        stop_reason: str | None = None
        caught_exc: BaseException | None = None
        try:
            while True:
                got_frame, _slow, stop_reason, caught_exc, want_downshift = (
                    self._pump_single_stream(cur_stream)
                )
                if got_frame:
                    any_frame = True
                if want_downshift:
                    swapped = self._maybe_abr_downshift(cur_stream)
                    if swapped is not None:
                        cur_stream = swapped
                        stop_reason = None
                        caught_exc = None
                        continue
                break
        except Exception as exc:  # noqa: BLE001
            caught_exc = exc
            stop_reason = "stream error"
            log.warning("remote-camera pump ended on error", exc_info=True)
        finally:
            should_cleanup = False
            frames = 0
            proc = getattr(cur_stream, "_proc", None)
            subprocess_exited = proc is not None and proc.poll() is not None
            with self._lock:
                if (
                    self._stream is cur_stream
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
                if not any_frame and start_cmd_id and frames == 0:
                    err_code = self._classify_stream_error(cur_stream, caught_exc)
                    self._emit_camera_ack(
                        cmd_id=start_cmd_id, ok=False, reason=err_code,
                    )
                try:
                    cur_stream.close()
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
            stream.close()
        if was_active:
            self._emit_audit(phase="stopped", frames=frames, reason=reason)
        log.info(
            "remote-camera session stopped (%s) after %d frames",
            reason,
            frames,
        )
