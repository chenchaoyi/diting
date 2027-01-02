#!/usr/bin/env python3
"""Mechanical Calm-UX, Human-First Copy, and Notification Posture Gate.

Enforces across desktop surfaces:
1. Menu Bar (`MenuBarPopoverView.swift`) stays monochrome-first at idle:
   - zero `Capsule()` status pills
   - zero ALL-CAPS badge chrome (`SIGNAL`, `GATEWAY`, `WAN / ISP`, `ALL CLEAR`,
     `ONLINE`, `FLAGGED`, `KNOWN`, `HIGH`, `MED`, `LOW`) in SwiftUI views
   - zero raw plumbing leaks (`pid <n>`, `ch: <id>`) in popover views
   - bounded `PopoverPillButton` budget across the entire popover + drawers
2. Python consumer-facing builders (`history_log.py`, `devices_cmd.py`) never:
   - compare `familiarity` against the non-existent `"new"` literal
   - leak raw `f"{code} · {sev}"` strings or backtick CLI commands in `todo` fields
3. Default notification posture (`notify_prefs.py`) stays calm out of the box
   (`mode="important"`, `desktop_banners=False`, `cooldown_s=900`, `rf=False`).
4. Every static `t("...")` key in consumer history/notify/gateway/checkup modules
   has a Chinese translation in `diting.i18n._ZH` and zero duplicate `_ZH` keys.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
POPOVER_SWIFT = REPO_ROOT / "helper/Sources/diting-tianer/MenuBarPopoverView.swift"
POPOVER_PILL_BUTTON_BUDGET = 28

BANNED_POPOVER_VIEW_SUBSTRINGS: tuple[str, ...] = (
    'Text("pid ',
    'Text("ch: ',
    'tr("SIGNAL"',
    'tr("GATEWAY"',
    'tr("WAN / ISP"',
    'tr("ALL CLEAR"',
    'FINDINGS"',
    'tr("UNAVAILABLE"',
    'tr("ONLINE"',
    'tr("FLAGGED"',
    'tr("KNOWN"',
    'tr("HIGH"',
    'tr("MED"',
    'tr("LOW"',
    "Capsule()",
)


def check_menubar_swift(swift_text: str, *, path_label: str = "MenuBarPopoverView.swift") -> list[str]:
    errors: list[str] = []
    marker = "// MARK: - Main Popover View"
    idx = swift_text.find(marker)
    if idx < 0:
        return [f"{path_label}: missing `{marker}` section marker"]
    view_body = swift_text[idx:]

    for needle in BANNED_POPOVER_VIEW_SUBSTRINGS:
        if needle in view_body:
            errors.append(
                f"{path_label}: banned noisy/plumbing UI token `{needle}` in SwiftUI popover view"
            )

    pill_calls = len(re.findall(r"\bPopoverPillButton\s*\(", view_body))
    if pill_calls > POPOVER_PILL_BUTTON_BUDGET:
        errors.append(
            f"{path_label}: PopoverPillButton count {pill_calls} exceeds calm budget "
            f"({POPOVER_PILL_BUTTON_BUDGET})"
        )
    return errors


def check_python_familiarity_and_consumer_copy(repo_root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    src_dir = repo_root / "src/diting"
    bad_fam_re = re.compile(r"""familiarity['"]?\s*(?:,\s*['"][^'"]*['"]\))?\s*[!=]=\s*['"]new['"]""")

    for py_path in sorted(src_dir.rglob("*.py")):
        rel = py_path.relative_to(repo_root).as_posix()
        text = py_path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if bad_fam_re.search(line):
                errors.append(
                    f"{rel}:{lineno}: invalid familiarity comparison against 'new' "
                    "(FamiliarityStore emits 'first_time' | 'occasional' | 'regular')"
                )

    for rel in ("src/diting/history_log.py", "src/diting/cli/devices_cmd.py"):
        target = repo_root / rel
        text = target.read_text(encoding="utf-8")
        if "{code} · {sev}" in text or "{code} - {sev}" in text:
            errors.append(f"{rel}: raw `{{code}} · {{sev}}` leak in consumer summary")
        tree = ast.parse(text, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "t":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    val = node.args[0].value
                    if "`diting " in val:
                        errors.append(
                            f"{rel}:{node.lineno}: consumer GUI string contains backtick CLI command: {val!r}"
                        )
    return errors


def check_i18n_and_notify_defaults(repo_root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    sys_path_added = False
    src_str = str(repo_root / "src")
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
        sys_path_added = True
    try:
        from diting import i18n, notify_prefs

        prefs = notify_prefs.default_prefs_dict()
        if prefs["mode"] != "important":
            errors.append(f"notify_prefs default mode must be 'important', got {prefs['mode']!r}")
        if prefs["desktop_banners"] is not False:
            errors.append("notify_prefs default desktop_banners must be False for calm daemon posture")
        if prefs["cooldown_s"] < 300:
            errors.append(f"notify_prefs default cooldown_s too low ({prefs['cooldown_s']}s < 300s)")
        if prefs["categories"].get("rf", True) is not False:
            errors.append("notify_prefs default categories['rf'] must be False")

        i18n_path = repo_root / "src/diting/i18n.py"
        i18n_tree = ast.parse(i18n_path.read_text(encoding="utf-8"), filename="src/diting/i18n.py")
        for node in i18n_tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "_ZH":
                dict_node = node.value
            elif isinstance(node, ast.Assign) and any(
                isinstance(t_node, ast.Name) and t_node.id == "_ZH" for t_node in node.targets
            ):
                dict_node = node.value
            else:
                continue
            if isinstance(dict_node, ast.Dict):
                seen_keys: dict[str, int] = {}
                for k_node in dict_node.keys:
                    if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                        if k_node.value in seen_keys:
                            errors.append(
                                f"src/diting/i18n.py:{k_node.lineno}: duplicate _ZH key "
                                f"(first at line {seen_keys[k_node.value]}): {k_node.value!r}"
                            )
                        else:
                            seen_keys[k_node.value] = k_node.lineno

        checked_modules = (
            "src/diting/_watchdog.py",
            "src/diting/companion/push_summary.py",
            "src/diting/insights.py",
            "src/diting/history_log.py",
            "src/diting/cli/notify_cmd.py",
            "src/diting/cli/devices_cmd.py",
            "src/diting/gateway_audit.py",
        )
        for rel in checked_modules:
            mod_path = repo_root / rel
            tree = ast.parse(mod_path.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "t":
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        en_key = node.args[0].value
                        if en_key not in i18n._ZH:
                            errors.append(f"{rel}:{node.lineno}: missing _ZH translation for {en_key!r}")
    finally:
        if sys_path_added and src_str in sys.path:
            sys.path.remove(src_str)
    return errors


def check_notification_human_copy_and_relay_fallbacks(repo_root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    apns_path = repo_root / "relay/src/apns.js"
    if not apns_path.is_file():
        errors.append(f"missing {apns_path}")
    else:
        apns_src = apns_path.read_text(encoding="utf-8")
        if "New ${category} activity" in apns_src:
            errors.append(
                "relay/src/apns.js: raw category enum fallback `New ${category} activity` is banned; "
                "use human-readable HUMAN_CATEGORY_FALLBACKS"
            )

    sys_path_added = False
    src_str = str(repo_root / "src")
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
        sys_path_added = True
    try:
        from diting import _watchdog, i18n
        from diting.companion.push_summary import push_summary

        samples = (
            {"type": "loss_burst", "target": "wan", "target_ip": "223.5.5.5", "loss_pct": 60},
            {"type": "latency_spike", "target": "router", "target_ip": "192.168.1.1", "rtt_ms": 240},
            {
                "type": "lan_host_seen",
                "ip": "192.168.1.128",
                "mac": "de:ad:be:ef:11:22",
                "is_randomised_mac": True,
            },
            {
                "type": "insight",
                "code": "evil_twin",
                "severity": "critical",
                "detail": {"ssid": "Home-5G", "new_vendor": "TP-Link Technologies Co., Ltd."},
            },
            {
                "type": "insight",
                "code": "deauth_storm",
                "severity": "critical",
                "detail": {"count": 7},
            },
        )
        banned_tokens = (
            "223.5.5.5",
            "192.168.1.1",
            "192.168.1.128",
            "de:ad:be:ef:11:22",
            "evil twin",
            "deauth",
        )
        prev_lang = i18n.get_lang()
        try:
            for lang in ("en", "zh"):
                i18n.set_lang(lang)
                for ev in samples:
                    nc = _watchdog.notify_content(ev)
                    ps = push_summary(ev)
                    rendered = " | ".join((nc["title"], nc["subtitle"], nc["body"], ps)).lower()
                    for tok in banned_tokens:
                        if tok in rendered:
                            errors.append(
                                f"notification human-copy leak ({lang}, {ev.get('type')}/{ev.get('code')}): "
                                f"banned token {tok!r} in {rendered!r}"
                            )
        finally:
            i18n.set_lang(prev_lang)
    finally:
        if sys_path_added and src_str in sys.path:
            sys.path.remove(src_str)
    return errors


def run_all_checks(repo_root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    popover_path = repo_root / "helper/Sources/diting-tianer/MenuBarPopoverView.swift"
    if not popover_path.is_file():
        errors.append(f"missing {popover_path}")
    else:
        errors.extend(check_menubar_swift(popover_path.read_text(encoding="utf-8")))
    errors.extend(check_python_familiarity_and_consumer_copy(repo_root))
    errors.extend(check_i18n_and_notify_defaults(repo_root))
    errors.extend(check_notification_human_copy_and_relay_fallbacks(repo_root))
    return errors


def main() -> int:
    errors = run_all_checks(REPO_ROOT)
    if errors:
        for err in errors:
            print(f"calm-ux-gate: {err}", file=sys.stderr)
        return 1
    print("calm-ux-gate: OK (Menu Bar monochrome budget, consumer copy, familiarity enum & notify posture)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
