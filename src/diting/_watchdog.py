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
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping

_MAC_OR_BSSID_RE = re.compile(r"^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.IGNORECASE)
_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_CORP_SUFFIX_RE = re.compile(
    r"(?:,?\s*(?:Communications?|Technologies|Technology|Electronics?|Corporation|Corp\.|"
    r"Company|Co\.?,?\s*Ltd\.?|Inc\.?|LLC|Ltd\.?|GmbH|S\.A\.|B\.V\.))+\s*$",
    re.IGNORECASE,
)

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


def clean_vendor_name(raw: Any) -> str:
    """Strip corporate suffixes (`, Inc.`, `Communications Co., Ltd.`) for concise alerts."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s or s == "—":
        return ""
    cleaned = _CORP_SUFFIX_RE.sub("", s).strip(" ,.-")
    return cleaned or s


def clean_host_label(raw: Any) -> str:
    """Strip `.local`/`.lan` mDNS suffixes and reject bare IP/MAC strings as display names."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s or s == "—":
        return ""
    for suffix in (".local.", ".local", ".lan"):
        if s.lower().endswith(suffix) and len(s) > len(suffix):
            s = s[: -len(suffix)]
            break
    if _IPV4_RE.match(s) or _MAC_OR_BSSID_RE.match(s):
        return ""
    return s


def friendly_target_label(raw_target: Any) -> str:
    """Translate canonical wire targets (`wan`, `router`) into plain human labels."""
    from .i18n import t

    if not isinstance(raw_target, str) or not raw_target.strip():
        return t("Internet connection")
    val = raw_target.strip()
    if val == "wan":
        return t("Internet connection")
    if val in ("router", "gw"):
        return t("Home router")
    return val


def friendly_device_class_label(raw_cls: Any) -> str:
    from .i18n import t

    if not isinstance(raw_cls, str) or not raw_cls.strip():
        return ""
    mapping = {
        "phone": "Phone",
        "computer": "Computer",
        "tablet": "Tablet",
        "tv": "Smart TV",
        "speaker": "Speaker",
        "camera": "Camera",
        "printer": "Printer",
        "router": "Router",
        "iot": "Smart device",
        "nas": "Storage",
        "watch": "Watch",
    }
    en = mapping.get(raw_cls.strip().lower())
    return t(en) if en else ""


def friendly_lan_device_name(payload: Mapping[str, Any]) -> str:
    """Resolve a human-friendly LAN device label without falling back to raw IP or MAC."""
    from .i18n import t

    for key in ("alias", "upnp_friendly_name", "bonjour_name", "hostname"):
        lbl = clean_host_label(payload.get(key))
        if lbl:
            return lbl
    vendor = clean_vendor_name(payload.get("vendor"))
    cls_lbl = friendly_device_class_label(payload.get("device_class"))
    if vendor and cls_lbl:
        return f"{vendor} {cls_lbl}"
    if vendor:
        return vendor
    if cls_lbl:
        return cls_lbl
    if payload.get("is_randomised_mac"):
        return t("Unidentified device (private address)")
    return t("Unidentified Wi-Fi device")


def notify_message(payload: dict) -> str:
    """Compose a short localized macOS notification body from an event dict."""
    from .i18n import t

    kind = payload.get("type")
    if kind == "rf_stir":
        raw_loc = str(payload.get("location") or "").strip()
        mag = payload.get("magnitude_db", "?")
        if not raw_loc or raw_loc == "?" or _MAC_OR_BSSID_RE.match(raw_loc):
            return t("Wireless signal change ({mag} dB)", mag=mag)
        return t(
            "RF stir at {loc} — σ {mag} dB",
            loc=raw_loc,
            mag=mag,
        )
    if kind == "latency_spike":
        return t(
            "Latency spike on {target}: {rtt} ms",
            target=friendly_target_label(payload.get("target", "?")),
            rtt=payload.get("rtt_ms", "?"),
        )
    if kind == "loss_burst":
        return t(
            "Loss burst on {target}: {loss}%",
            target=friendly_target_label(payload.get("target", "?")),
            loss=payload.get("loss_pct", "?"),
        )
    if kind == "lan_host_seen":
        name = friendly_lan_device_name(payload)
        return t("New device joined your home Wi-Fi: {name}", name=name)
    if kind == "insight":
        summary = payload.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary
        from .insights import format_insight_summary

        code = str(payload.get("code") or "insight")
        detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else None
        return format_insight_summary(code, detail)
    return f"event {kind}"


def notify_content(payload: dict) -> dict[str, Any]:
    """Compose structured macOS notification fields + Menu Bar drawer routing metadata."""
    from .i18n import t

    kind = str(payload.get("type") or "")
    code = str(payload.get("code") or "")
    body = notify_message(payload)
    title = "diting"
    subtitle = ""
    drawer = "history"
    category = "network"
    identifier = "diting.alert.general"

    if kind == "lan_host_seen":
        title = t("New device on home Wi-Fi")
        subtitle = friendly_lan_device_name(payload)
        body = t("Tap to verify or mark as a trusted household device.")
        drawer = "devices"
        category = "devices"
        identifier = "diting.alert.devices"
    elif kind == "latency_spike":
        raw_t = str(payload.get("target") or "")
        title = t("Home router lag") if raw_t in ("router", "gw") else t("Internet connection lag")
        subtitle = f"{friendly_target_label(raw_t)} · {payload.get('rtt_ms', '?')} ms"
        drawer = "history"
        category = "network"
        identifier = "diting.alert.connectivity"
    elif kind == "loss_burst":
        raw_t = str(payload.get("target") or "")
        title = t("Home router packet loss") if raw_t in ("router", "gw") else t("Internet packet loss")
        subtitle = f"{friendly_target_label(raw_t)} · {payload.get('loss_pct', '?')}%"
        drawer = "history"
        category = "network"
        identifier = "diting.alert.connectivity"
    elif kind == "rf_stir":
        title = t("Wireless signal change")
        drawer = "history"
        category = "network"
        identifier = "diting.alert.rf"
    elif kind == "insight":
        if code == "new_device_cluster":
            title = t("New devices nearby")
            drawer = "devices"
            category = "devices"
            identifier = "diting.alert.devices"
        elif code in (
            "evil_twin",
            "deauth_storm",
            "security_downgrade",
            "follows_you",
            "arp_spoof",
            "dns_hijack",
        ) or str(payload.get("severity") or "").lower() == "critical":
            title = t("Security alert")
            drawer = "checkup"
            category = "security"
            identifier = f"diting.alert.security.{code or 'threat'}"
        else:
            title = t("Network health notice")
            drawer = "history"
            category = "network"
            identifier = "diting.alert.connectivity"

    user_info: dict[str, str] = {
        "drawer": drawer,
        "category": category,
        "event_type": kind,
    }
    if code:
        user_info["code"] = code
    return {
        "title": title,
        "subtitle": subtitle,
        "body": body,
        "identifier": identifier,
        "user_info": user_info,
    }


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
    if notifier is not None:
        await notifier(title="diting", message=notify_message(payload))
        return
    content = notify_content(payload)
    await _macos_notify(
        title=content["title"],
        subtitle=content["subtitle"],
        message=content["body"],
        identifier=content["identifier"],
        user_info=content["user_info"],
    )


async def _macos_notify(
    *,
    title: str,
    message: str,
    subtitle: str = "",
    identifier: str = "",
    user_info: Mapping[str, Any] | None = None,
    timeout_s: float = 3.0,
) -> None:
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
        extra_args: list[str] = []
        if subtitle:
            extra_args.extend(["--subtitle", subtitle])
        if identifier:
            extra_args.extend(["--id", identifier])
        if user_info:
            extra_args.extend([
                "--user-info",
                json.dumps(dict(user_info), separators=(",", ":"), ensure_ascii=False),
            ])
        argv = _helper._helper_argv(
            binary, "notify",
            "--title", title,
            "--body", message,
            *extra_args,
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
