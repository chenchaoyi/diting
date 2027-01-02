"""Anomaly watchdog — notification side-effect for monitor and TUI.

Owns three pieces:

* :class:`WatchdogConfig` — env-var-driven settings.
* :class:`SilenceClock` — per-(event_type, target) cooldown so a
  sustained anomaly produces one banner per silence window rather
  than one per detector tick.
* :func:`maybe_notify` — the entry point both call sites share.

Silence window state is in-memory only; restart resets it (a feature —
first notification after restart per active anomaly class is desirable).
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping

_VALID_STIR_GATES = ("high", "medium", "all")
_DEFAULT_SILENCE_S = 60
_MIN_SILENCE_S = 3
_MAX_SILENCE_S = 3600
_DEFAULT_STIR_GATE = "high"


@dataclass(frozen=True)
class WatchdogConfig:
    silence_window_s: int = _DEFAULT_SILENCE_S
    stir_confidence: str = _DEFAULT_STIR_GATE

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None
    ) -> "WatchdogConfig":
        e = os.environ if env is None else env
        silence = _parse_silence(e.get("DITING_NOTIFY_SILENCE_S"))
        gate = _parse_stir_gate(e.get("DITING_NOTIFY_STIR_CONFIDENCE"))
        return cls(silence_window_s=silence, stir_confidence=gate)


def _parse_silence(raw: str | None) -> int:
    if raw is None or raw == "":
        return _DEFAULT_SILENCE_S
    try:
        n = int(raw)
    except (TypeError, ValueError):
        _warn(
            f"DITING_NOTIFY_SILENCE_S={raw!r} not an integer in "
            f"[{_MIN_SILENCE_S}, {_MAX_SILENCE_S}]; using default "
            f"{_DEFAULT_SILENCE_S}"
        )
        return _DEFAULT_SILENCE_S
    if not (_MIN_SILENCE_S <= n <= _MAX_SILENCE_S):
        _warn(
            f"DITING_NOTIFY_SILENCE_S={raw} out of range "
            f"[{_MIN_SILENCE_S}, {_MAX_SILENCE_S}]; using default "
            f"{_DEFAULT_SILENCE_S}"
        )
        return _DEFAULT_SILENCE_S
    return n


def _parse_stir_gate(raw: str | None) -> str:
    if raw is None or raw == "":
        return _DEFAULT_STIR_GATE
    if raw not in _VALID_STIR_GATES:
        _warn(
            f"DITING_NOTIFY_STIR_CONFIDENCE={raw!r} not one of "
            f"{_VALID_STIR_GATES}; using default {_DEFAULT_STIR_GATE!r}"
        )
        return _DEFAULT_STIR_GATE
    return raw


def _warn(message: str) -> None:
    print(f"diting: warning: {message}", file=sys.stderr)


_MAX_SILENCE_ENTRIES = 4096


class SilenceClock:
    """Per-(event_type, target) cooldown clock.

    ``should_fire`` returns ``True`` when no prior fire is recorded for
    ``(kind, target)`` OR when ``now - last >= window_s``. The clock
    records the new timestamp only when it returns ``True``, so callers
    that decline to fire (e.g. severity-gated out before this point)
    must not have called ``should_fire`` at all. Bounded to prevent
    unbounded memory growth over 24x7 runs.
    """

    def __init__(
        self, window_s: int, *, max_entries: int = _MAX_SILENCE_ENTRIES
    ) -> None:
        self._window_s = window_s
        self._max_entries = max(1, max_entries)
        self._last_fired_at: dict[tuple[str, str], float] = {}

    def should_fire(self, kind: str, target: str, now: float) -> bool:
        key = (kind, target)
        last = self._last_fired_at.get(key)
        if last is not None and (now - last) < self._window_s:
            return False
        if len(self._last_fired_at) >= self._max_entries and key not in self._last_fired_at:
            # First prune expired entries; if still full, evict oldest.
            cutoff = now - self._window_s
            expired = [k for k, ts in self._last_fired_at.items() if ts <= cutoff]
            for k in expired:
                self._last_fired_at.pop(k, None)
            while len(self._last_fired_at) >= self._max_entries:
                oldest = min(self._last_fired_at, key=self._last_fired_at.__getitem__)
                self._last_fired_at.pop(oldest, None)
        self._last_fired_at[key] = now
        return True


def should_notify_stir(payload: dict, gate: str) -> bool:
    """Severity gate for ``rf_stir`` events.

    ``gate`` is one of ``"high" / "medium" / "all"`` (already validated
    by :class:`WatchdogConfig`). Returns True iff the payload's
    confidence meets the gate.
    """
    confidence = payload.get("confidence")
    if gate == "all":
        return True
    if gate == "medium":
        return confidence in ("medium", "high")
    return confidence == "high"


def notify_message(payload: dict) -> str:
    """Compose a short localized macOS notification body from an event dict."""
    from .i18n import t

    kind = payload.get("type")
    if kind == "rf_stir":
        return t(
            "RF stir at {loc} — σ {mag} dB",
            loc=payload.get("location", "?"),
            mag=payload.get("magnitude_db", "?"),
        )
    if kind == "latency_spike":
        return t(
            "Latency spike on {target}: {rtt} ms",
            target=payload.get("target", "?"),
            rtt=payload.get("rtt_ms", "?"),
        )
    if kind == "loss_burst":
        return t(
            "Loss burst on {target}: {loss}%",
            target=payload.get("target", "?"),
            loss=payload.get("loss_pct", "?"),
        )
    if kind == "lan_host_seen":
        name = (
            payload.get("bonjour_name")
            or payload.get("hostname")
            or payload.get("vendor")
            or payload.get("ip")
            or payload.get("mac")
            or "?"
        )
        return t("New device joined your home Wi-Fi: {name}", name=name)
    if kind == "insight":
        return str(payload.get("summary") or payload.get("code", "insight"))
    return f"event {kind}"


NotifierCallable = Callable[..., Awaitable[None]]


async def maybe_notify(
    payload: dict,
    *,
    target: str,
    clock: SilenceClock,
    config: WatchdogConfig,
    notifier: NotifierCallable | None = None,
    prefs: object | None = None,
    familiarity: object | None = None,
    scene: str = "home",
    explicit_opt_in: bool = False,
) -> None:
    """Apply user notification preferences + severity gate + silence window."""
    kind = str(payload.get("type") or "")
    code = str(payload.get("code") or "")
    if code == "camera_session":
        return

    if familiarity is not None:
        is_muted = getattr(familiarity, "is_muted", None)
        if callable(is_muted) and (
            is_muted(f"alert:{kind}")
            or is_muted(f"alert:{target}")
            or (code and is_muted(f"alert:{code}"))
            or is_muted(kind)
            or is_muted(target)
        ):
            return

    coalesce_target = target
    if prefs is not None:
        allows_fn = getattr(prefs, "allows_alert", None)
        if callable(allows_fn):
            allowed, key = allows_fn(
                payload,
                surface="desktop",
                scene=scene,
                explicit_desktop_opt_in=explicit_opt_in,
            )
            if not allowed:
                return
            if key:
                coalesce_target = key
        snap_fn = getattr(prefs, "snapshot", None)
        if callable(snap_fn):
            try:
                cd_s = int(snap_fn().get("cooldown_s") or config.silence_window_s)
                clock._window_s = max(config.silence_window_s, cd_s)
            except Exception:
                pass

    if kind == "rf_stir":
        if not should_notify_stir(payload, config.stir_confidence):
            return
    elif kind == "insight":
        if payload.get("severity") not in ("note", "warn", "critical"):
            return
    elif kind == "lan_host_seen":
        if prefs is None:
            return
    elif kind not in ("latency_spike", "loss_burst"):
        return
    if not clock.should_fire(kind, coalesce_target, time.monotonic()):
        return
    fn = notifier if notifier is not None else _macos_notify
    await fn(title="diting", message=notify_message(payload))


async def _macos_notify(*, title: str, message: str, timeout_s: float = 3.0) -> None:
    """Post a macOS notification via the diting helper bundle.

    The helper's `notify` subcommand uses `UNUserNotificationCenter`
    under the bundle's identity, so the notification carries the
    bundle's AppIcon (the diting logo) — unlike the legacy
    `osascript -e 'display notification'` path which always
    attached the AppleScript scroll icon.

    Best-effort: if the helper isn't installed or doesn't respond in
    time, the notification is silently skipped. The watchdog's
    contract is fire-and-forget; we never propagate an exception
    into the TUI's event loop.
    """
    # Imported lazily to keep this module's import path free of the
    # macos_backend / pyobjc graph — _watchdog runs in `diting monitor`
    # (headless CLI) as well as the TUI, and we don't want to drag
    # CoreWLAN into the import surface of the simpler path.
    from . import _helper

    binary = _helper.find_helper()
    if binary is None:
        return
    proc = None
    try:
        argv = _helper._helper_argv(
            binary, "notify",
            "--title", title,
            "--body", message,
        )
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=timeout_s)
    except asyncio.TimeoutError:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await proc.wait()
            except Exception:
                pass
    except (FileNotFoundError, OSError):
        pass
