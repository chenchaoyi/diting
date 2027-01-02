"""``diting notify`` CLI subcommand — inspect and control notification policy."""

from __future__ import annotations

import json
import math
import re
import sys

from ..i18n import t
from ..notify_prefs import (
    MAX_COOLDOWN_S,
    MIN_COOLDOWN_S,
    VALID_NOTIFY_CATEGORIES,
    VALID_NOTIFY_MODES,
    NotificationPrefsStore,
)
from . import registry as _registry

_MODE_LABELS = {
    "important": "Important only (threats, home strangers, sustained drops)",
    "threats_only": "Security threats only",
    "all": "All activity (includes jitter, link & RF motion)",
    "off": "Off (silent timeline only)",
}


def _parse_duration_seconds(raw: str) -> float | None:
    s = raw.strip().lower()
    if s in ("off", "none", "0", "resume", "clear"):
        return 0.0
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([smhd]?)", s)
    if not m:
        return None
    mult = {"": 1.0, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}[m.group(2)]
    try:
        val = float(m.group(1)) * mult
    except ValueError:
        return None
    return val if (math.isfinite(val) and val >= 0) else None


def _parse_bool_toggle(raw: str) -> bool | None:
    s = raw.strip().lower()
    if s in ("on", "true", "1", "yes", "enable", "enabled"):
        return True
    if s in ("off", "false", "0", "no", "disable", "disabled"):
        return False
    return None


def _parse_hhmm(raw: str) -> int | None:
    m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", raw.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def _fmt_hhmm(minutes: int) -> str:
    m = max(0, min(1439, int(minutes)))
    return f"{m // 60:02d}:{m % 60:02d}"


def _print_status(snap: dict, *, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps(snap, ensure_ascii=False))
        return
    mode = str(snap.get("mode") or "important")
    mode_desc = t(_MODE_LABELS.get(mode, mode))
    print(f"{t('Notification mode')}: {mode} — {mode_desc}")
    if snap.get("snoozed") and snap.get("snooze_until"):
        print(f"  {t('Paused until')}: {snap['snooze_until']}")
    desk_str = t("on") if snap.get("desktop_banners") else t("off")
    mob_str = t("on") if snap.get("mobile_push") else t("off")
    cd_min = max(1, round(int(snap.get("cooldown_s", 900)) / 60))
    print(
        f"  {t('Mac banners')}: {desk_str}  ·  {t('Mobile push')}: {mob_str}  ·  "
        f"{t('Cooldown')}: {cd_min}m"
    )
    cats = snap.get("categories") or {}
    enabled_cats = [k for k in VALID_NOTIFY_CATEGORIES if cats.get(k)]
    cats_label = ", ".join(enabled_cats) if enabled_cats else t("(none)")
    print(f"  {t('Categories')}: {cats_label}")
    qh = snap.get("quiet_hours") or {}
    if qh.get("enabled"):
        window = f"{_fmt_hhmm(qh.get('start_min', 1380))}–{_fmt_hhmm(qh.get('end_min', 480))}"
        print(f"  {t('Quiet hours')}: {window}")
    else:
        print(f"  {t('Quiet hours')}: {t('off')}")


def _run_notify_cmd(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("notify"), end="")
        return

    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]

    store = NotificationPrefsStore()
    action = rest.pop(0) if rest else "status"

    if action == "status":
        if rest:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="notify", opt=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        _print_status(store.snapshot(), json_mode=json_mode)
        return

    if action == "mode":
        if len(rest) != 1 or rest[0].strip().lower() not in VALID_NOTIFY_MODES:
            _registry._emit_cli_error(
                t(
                    "diting notify mode: expected one of {modes}",
                    modes=", ".join(VALID_NOTIFY_MODES),
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        target_mode = rest[0].strip().lower()
        patch: dict = {"mode": target_mode}
        if target_mode != "off":
            patch["snooze_s"] = 0.0
        snap = store.update(patch)
        _print_status(snap, json_mode=json_mode)
        return

    if action in ("snooze", "pause"):
        if len(rest) != 1:
            _registry._emit_cli_error(
                t("diting notify snooze: expected duration (e.g. 1h, 8h, 24h, off)"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        dur = _parse_duration_seconds(rest[0])
        if dur is None:
            _registry._emit_cli_error(
                t("diting notify snooze: invalid duration {val!r}", val=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        snap = store.update({"snooze_s": dur})
        _print_status(snap, json_mode=json_mode)
        return

    if action == "resume":
        if rest:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="notify", opt=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        cur = store.snapshot()
        patch = {"snooze_s": 0.0}
        if cur.get("mode") == "off":
            patch["mode"] = "important"
        snap = store.update(patch)
        _print_status(snap, json_mode=json_mode)
        return

    if action in ("desktop", "mobile"):
        if len(rest) != 1:
            _registry._emit_cli_error(
                t("diting notify {sub}: expected on or off", sub=action),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        flag = _parse_bool_toggle(rest[0])
        if flag is None:
            _registry._emit_cli_error(
                t("diting notify {sub}: expected on or off", sub=action),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        key = "desktop_banners" if action == "desktop" else "mobile_push"
        snap = store.update({key: flag})
        _print_status(snap, json_mode=json_mode)
        return

    if action == "cooldown":
        if len(rest) != 1:
            _registry._emit_cli_error(
                t("diting notify cooldown: expected duration (e.g. 5m, 15m, 1h)"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        dur = _parse_duration_seconds(rest[0])
        if dur is None or not (MIN_COOLDOWN_S <= dur <= MAX_COOLDOWN_S):
            _registry._emit_cli_error(
                t("diting notify cooldown: duration must be between 60s and 24h"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        snap = store.update({"cooldown_s": int(round(dur))})
        _print_status(snap, json_mode=json_mode)
        return

    if action == "category":
        if len(rest) != 2 or rest[0].strip().lower() not in VALID_NOTIFY_CATEGORIES:
            _registry._emit_cli_error(
                t(
                    "diting notify category: expected <{cats}> <on|off>",
                    cats="|".join(VALID_NOTIFY_CATEGORIES),
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        cat_name = rest[0].strip().lower()
        flag = _parse_bool_toggle(rest[1])
        if flag is None:
            _registry._emit_cli_error(
                t("diting notify {sub}: expected on or off", sub="category"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        snap = store.update({"categories": {cat_name: flag}})
        _print_status(snap, json_mode=json_mode)
        return

    if action == "quiet-hours":
        if not rest:
            _registry._emit_cli_error(
                t("diting notify quiet-hours: expected off or HH:MM-HH:MM"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        spec = rest[0].strip().lower()
        if len(rest) > 1:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="notify", opt=rest[1]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        if spec in ("off", "disable", "disabled", "false"):
            snap = store.update({"quiet_hours": {"enabled": False}})
            _print_status(snap, json_mode=json_mode)
            return
        parts = spec.split("-", 1)
        if len(parts) != 2:
            _registry._emit_cli_error(
                t("diting notify quiet-hours: expected off or HH:MM-HH:MM"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        st_min = _parse_hhmm(parts[0])
        en_min = _parse_hhmm(parts[1])
        if st_min is None or en_min is None or st_min == en_min:
            _registry._emit_cli_error(
                t("diting notify quiet-hours: invalid HH:MM-HH:MM range"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        snap = store.update(
            {
                "quiet_hours": {
                    "enabled": True,
                    "start_min": st_min,
                    "end_min": en_min,
                }
            }
        )
        _print_status(snap, json_mode=json_mode)
        return

    _registry._emit_cli_error(
        t("diting {cmd}: unknown action or option {opt!r}", cmd="notify", opt=action),
        json_mode=json_mode,
        code=2,
    )
    sys.exit(2)
