"""Persistent end-to-end notification preferences (`notifications.json`).

Shared across:
- ``diting daemon`` / ``diting --notify`` desktop macOS banners (``_watchdog``)
- ``PushPolicy`` companion APNs doorbell vs silent timeline sync (``X-Diting-Silent: 1``)
- ``diting notify`` CLI subcommand
- ``diting.app`` Menu Bar inline Alert Controls
- ``diting-mobile`` bidirectional ``notifications.configure`` & ``desktop_status`` sync

Stored at ``~/.config/diting/notifications.json`` (``0o600``) and hot-reloaded on
``st_mtime_ns`` changes so mutations from Menu Bar, CLI, or Mobile apply to the
running daemon immediately without restarts.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from .paths import atomic_write_text, resolve_user_file

NOTIFY_PREFS_FILENAME = "notifications.json"

VALID_NOTIFY_MODES: tuple[str, ...] = (
    "off",
    "threats_only",
    "important",
    "all",
)

VALID_NOTIFY_CATEGORIES: tuple[str, ...] = (
    "security",
    "devices",
    "network",
    "rf",
)

DEFAULT_COOLDOWN_S = 900
MIN_COOLDOWN_S = 60
MAX_COOLDOWN_S = 86400

# Events that NEVER ring an audible desktop banner or APNs doorbell in any mode
# (they still sync silently to the timeline / 7-day report).
ALWAYS_SILENT_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "bonjour_service_seen",
        "ble_device_seen",
        "lan_host_dhcp_rotation",
        "roam",
        "network_change",
        "link_state",
        "session_meta",
        "lan_active_probe_consented",
        "desktop_status",
        "lan_snapshot",
        "checkup_result",
        "command_ack",
    }
)

ALWAYS_SILENT_INSIGHT_CODES: frozenset[str] = frozenset(
    {
        "camera_session",
        "band_steering",
    }
)


def default_notify_prefs_path(path: Path | None = None) -> Path:
    """Resolve the persistent ``notifications.json`` path."""
    if path is not None:
        return Path(path).expanduser()
    return resolve_user_file(
        NOTIFY_PREFS_FILENAME,
        env_var="DITING_NOTIFY_PREFS",
    )


def default_prefs_dict() -> dict[str, Any]:
    """Return a fresh copy of the calm-by-default notification configuration."""
    return {
        "mode": "important",
        "desktop_banners": False,
        "mobile_push": True,
        "cooldown_s": DEFAULT_COOLDOWN_S,
        "categories": {
            "security": True,
            "devices": True,
            "network": True,
            "rf": False,
        },
        "snooze_until": None,
        "quiet_hours": {
            "enabled": False,
            "start_min": 23 * 60,
            "end_min": 8 * 60,
            "tz_offset_min": None,
        },
    }


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    if isinstance(val, bool):
        return default
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_prefs_dict(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Sanitize and fill missing keys on a raw prefs mapping."""
    base = default_prefs_dict()
    if not isinstance(raw, Mapping):
        return base

    mode = str(raw.get("mode") or "").strip().lower()
    if mode in VALID_NOTIFY_MODES:
        base["mode"] = mode

    if isinstance(raw.get("desktop_banners"), bool):
        base["desktop_banners"] = raw["desktop_banners"]
    if isinstance(raw.get("mobile_push"), bool):
        base["mobile_push"] = raw["mobile_push"]

    base["cooldown_s"] = _clamp_int(
        raw.get("cooldown_s"),
        MIN_COOLDOWN_S,
        MAX_COOLDOWN_S,
        DEFAULT_COOLDOWN_S,
    )

    cats = raw.get("categories")
    if isinstance(cats, Mapping):
        for key in VALID_NOTIFY_CATEGORIES:
            if isinstance(cats.get(key), bool):
                base["categories"][key] = cats[key]

    snooze_dt = _parse_iso_dt(raw.get("snooze_until"))
    base["snooze_until"] = snooze_dt.isoformat() if snooze_dt is not None else None

    qh = raw.get("quiet_hours")
    if isinstance(qh, Mapping):
        if isinstance(qh.get("enabled"), bool):
            base["quiet_hours"]["enabled"] = qh["enabled"]
        base["quiet_hours"]["start_min"] = _clamp_int(
            qh.get("start_min"), 0, 1439, base["quiet_hours"]["start_min"]
        )
        base["quiet_hours"]["end_min"] = _clamp_int(
            qh.get("end_min"), 0, 1439, base["quiet_hours"]["end_min"]
        )
        tz_raw = qh.get("tz_offset_min")
        if tz_raw is None:
            base["quiet_hours"]["tz_offset_min"] = None
        elif not isinstance(tz_raw, bool):
            try:
                base["quiet_hours"]["tz_offset_min"] = max(-840, min(840, int(tz_raw)))
            except (TypeError, ValueError):
                pass

    return base


def classify_event_alert_category(payload: Mapping[str, Any]) -> tuple[str | None, bool]:
    """Return ``(category, is_critical)`` for a wire/watchdog event payload.

    Categories: ``"security" | "devices" | "network" | "rf" | None``.
    ``None`` means the event is strictly silent telemetry.
    """
    etype = str(payload.get("type") or "")
    if etype in ALWAYS_SILENT_EVENT_TYPES or payload.get("at_launch"):
        return None, False

    if etype == "lan_host_seen":
        return "devices", False

    if etype == "rf_stir":
        return "rf", False

    if etype in ("latency_spike", "loss_burst"):
        return "network", False

    if etype == "insight":
        code = str(payload.get("code") or "")
        if code in ALWAYS_SILENT_INSIGHT_CODES:
            return None, False
        sev = str(payload.get("severity") or "info").lower()
        if sev == "info":
            return None, False
        is_crit = sev == "critical"
        if is_crit or code in (
            "evil_twin",
            "security_downgrade",
            "deauth_storm",
            "follows_you",
            "arp_spoof",
            "dns_hijack",
        ):
            return "security", is_crit
        if code == "new_device_cluster":
            return "devices", False
        return "network", False

    return None, False


class NotificationPrefsStore:
    """Thread-safe, ``st_mtime_ns`` hot-reloading persistent notification policy."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = default_notify_prefs_path(path)
        self._lock = threading.RLock()
        self._prefs: dict[str, Any] = default_prefs_dict()
        self._loaded_mtime_ns: int | None = None
        self.reload_if_changed(force=True)

    @property
    def path(self) -> Path:
        return self._path

    def reload_if_changed(self, *, force: bool = False) -> dict[str, Any]:
        with self._lock:
            try:
                st = self._path.stat()
                mtime_ns: int | None = st.st_mtime_ns
            except OSError:
                mtime_ns = None

            if not force and mtime_ns == self._loaded_mtime_ns:
                return self._snapshot_unlocked()

            if mtime_ns is None:
                self._prefs = default_prefs_dict()
                self._loaded_mtime_ns = None
                return self._snapshot_unlocked()

            try:
                doc = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = None
            self._prefs = normalize_prefs_dict(doc if isinstance(doc, Mapping) else None)
            self._loaded_mtime_ns = mtime_ns
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self) -> dict[str, Any]:
        return json.loads(json.dumps(self._prefs))

    def snapshot(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return a normalized copy of preferences plus active ``snoozed`` flag."""
        prefs = self.reload_if_changed()
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        snooze_dt = _parse_iso_dt(prefs.get("snooze_until"))
        is_snoozed = snooze_dt is not None and snooze_dt > ref
        if snooze_dt is not None and not is_snoozed:
            prefs["snooze_until"] = None
        prefs["snoozed"] = is_snoozed
        return prefs

    def save(self, new_prefs: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            normalized = normalize_prefs_dict(new_prefs)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(
                self._path,
                json.dumps(normalized, indent=2, ensure_ascii=False) + "\n",
                mode=0o600,
            )
            self._prefs = normalized
            try:
                self._loaded_mtime_ns = self._path.stat().st_mtime_ns
            except OSError:
                self._loaded_mtime_ns = None
            return self._snapshot_unlocked()

    def update(self, patch: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
        """Merge a partial patch (from CLI, Menu Bar, or ``notifications.configure``)
        and persist atomically at ``0o600``."""
        with self._lock:
            cur = self.reload_if_changed()
            merged: dict[str, Any] = dict(cur)
            if "mode" in patch:
                mode_val = str(patch.get("mode") or "").strip().lower()
                if mode_val in VALID_NOTIFY_MODES:
                    merged["mode"] = mode_val
            if isinstance(patch.get("desktop_banners"), bool):
                merged["desktop_banners"] = patch["desktop_banners"]
            if isinstance(patch.get("mobile_push"), bool):
                merged["mobile_push"] = patch["mobile_push"]
            if "cooldown_s" in patch and not isinstance(patch.get("cooldown_s"), bool):
                merged["cooldown_s"] = _clamp_int(
                    patch.get("cooldown_s"),
                    MIN_COOLDOWN_S,
                    MAX_COOLDOWN_S,
                    cur["cooldown_s"],
                )
            if isinstance(patch.get("categories"), Mapping):
                cats = dict(cur["categories"])
                for k in VALID_NOTIFY_CATEGORIES:
                    if isinstance(patch["categories"].get(k), bool):
                        cats[k] = patch["categories"][k]
                merged["categories"] = cats
            if "snooze_s" in patch:
                ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
                try:
                    dur_s = float(patch["snooze_s"] or 0.0)
                except (TypeError, ValueError):
                    dur_s = 0.0
                if dur_s <= 0:
                    merged["snooze_until"] = None
                else:
                    clamped = min(dur_s, 7 * 86400.0)
                    merged["snooze_until"] = (ref + timedelta(seconds=clamped)).isoformat()
            elif "snooze_until" in patch:
                merged["snooze_until"] = patch.get("snooze_until")
            if isinstance(patch.get("quiet_hours"), Mapping):
                qh = dict(cur["quiet_hours"])
                qh.update(patch["quiet_hours"])
                merged["quiet_hours"] = qh
            self.save(merged)
            return self.snapshot(now=now)

    def is_in_quiet_hours(self, now: datetime | None = None) -> bool:
        prefs = self.reload_if_changed()
        qh = prefs.get("quiet_hours") or {}
        if not qh.get("enabled"):
            return False
        ref = now or datetime.now().astimezone()
        tz_off = qh.get("tz_offset_min")
        if isinstance(tz_off, int):
            local_dt = ref.astimezone(timezone(timedelta(minutes=tz_off)))
        else:
            local_dt = ref.astimezone()
        cur_min = local_dt.hour * 60 + local_dt.minute
        start_min = int(qh.get("start_min", 23 * 60))
        end_min = int(qh.get("end_min", 8 * 60))
        if start_min == end_min:
            return False
        if start_min < end_min:
            return start_min <= cur_min < end_min
        return cur_min >= start_min or cur_min < end_min

    def allows_alert(
        self,
        payload: Mapping[str, Any],
        *,
        surface: str,
        scene: str = "home",
        now: datetime | None = None,
        explicit_desktop_opt_in: bool = False,
    ) -> tuple[bool, str | None]:
        """Decide whether ``payload`` warrants an audible/visible interruption on
        ``surface`` (``"desktop"`` or ``"mobile"``), returning ``(allowed, coalesce_key)``.
        """
        cat, is_critical = classify_event_alert_category(payload)
        if cat is None:
            return False, None

        ref = now or datetime.now().astimezone()
        prefs = self.snapshot(now=ref)
        mode = prefs["mode"]
        if mode == "off" or prefs.get("snoozed"):
            return False, None

        if surface == "desktop":
            if not (explicit_desktop_opt_in or prefs.get("desktop_banners", False)):
                return False, None
        elif surface == "mobile":
            if not prefs.get("mobile_push", True):
                return False, None

        if not prefs["categories"].get(cat, True):
            return False, None

        if not is_critical and self.is_in_quiet_hours(ref):
            return False, None

        etype = str(payload.get("type") or "")
        code = str(payload.get("code") or "")
        sev = str(payload.get("severity") or "").lower()

        if mode == "threats_only":
            return (True, f"threat:{code or etype}") if is_critical else (False, None)

        if mode == "important":
            if is_critical:
                return True, f"threat:{code or etype}"
            if etype == "lan_host_seen":
                # Only alert on genuinely unfamiliar arrivals in `home` scene,
                # coalesced across bursts so waking multiple home devices fires at most once.
                if str(scene or "home") != "home":
                    return False, None
                fam = str(payload.get("familiarity") or "")
                if fam and fam != "first_time":
                    return False, None
                if payload.get("salience") == "low":
                    return False, None
                return True, "home_new_lan"
            if etype == "insight":
                # Suppress routine `note` insights (e.g. `latency_without_loss`,
                # `new_device_cluster` in offices); only surface sustained `warn`
                # connectivity drops.
                if sev != "warn":
                    return False, None
                if code == "loss_observed":
                    detail = payload.get("detail")
                    bursts = int(detail.get("bursts", 1)) if isinstance(detail, Mapping) else 1
                    if bursts < 2:
                        return False, None
                return True, f"insight:{code}"
            # Single `latency_spike`, `loss_burst`, and `rf_stir` stay silent in `important`.
            return False, None

        # mode == "all"
        if etype == "lan_host_seen":
            if payload.get("salience") == "low":
                return False, None
            return True, f"lan:{payload.get('mac') or 'host'}"
        if etype == "insight":
            return True, f"insight:{code}"
        if etype in ("latency_spike", "loss_burst"):
            return True, f"{etype}:{payload.get('target_ip') or payload.get('target') or '?'}"
        if etype == "rf_stir":
            return True, f"rf_stir:{payload.get('location') or payload.get('bssid') or '?'}"
        return False, None
