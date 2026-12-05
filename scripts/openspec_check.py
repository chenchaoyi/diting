#!/usr/bin/env python3
"""Validate pinned OpenSpec 2.x output without mislabelling launcher failures.

Adapted from gtmux's openspec_check.py:
- Pins @fission-ai/openspec@2.2.0 so upstream CLI warning additions cannot
  silently break green repos on someone else's release schedule.
- Uses `--json` output to separate tool/launcher failures (exit 2) from real
  spec/change validation failures (exit 1).
- Explicitly exempts only the legacy >500-char prose length WARNING while
  keeping `--strict` zero-tolerance for all other warnings and errors.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

OPENSPEC_VERSION = "2.2.0"
LEGACY_PROSE_LEN_WARNING = (
    "Requirement text is very long (>500 characters). Move examples and edge cases into "
    "scenarios, or split it into separate requirements that each state one behavior."
)


def resolve_runner() -> list[str]:
    """Use a local openspec binary if it matches the pinned version, else npx."""
    local = shutil.which("openspec")
    if local:
        try:
            ver = subprocess.run(
                [local, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if ver.returncode == 0 and ver.stdout.strip() == OPENSPEC_VERSION:
                return [local]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ["npx", "--yes", f"@fission-ai/openspec@{OPENSPEC_VERSION}"]


def build_command(mode: str, change_id: str | None = None) -> list[str]:
    base = resolve_runner()
    if mode == "specs":
        return [*base, "validate", "--specs", "--strict", "--json"]
    if mode == "changes":
        return [*base, "validate", "--changes", "--strict", "--json"]
    if mode == "change" and change_id:
        return [*base, "validate", change_id, "--strict", "--json"]
    raise ValueError(f"Unsupported mode: {mode}")


def blocking_issues(item: dict) -> list[dict] | None:
    issues = item.get("issues")
    if not isinstance(issues, list):
        return None
    blocking = [
        iss
        for iss in issues
        if isinstance(iss, dict)
        and iss.get("level") != "INFO"
        and not (
            iss.get("level") == "WARNING"
            and isinstance(iss.get("message"), str)
            and iss["message"].endswith(LEGACY_PROSE_LEN_WARNING)
        )
    ]
    if not item.get("valid") and not issues:
        return [
            {
                "level": "ERROR",
                "path": "file",
                "message": "Item marked invalid without issue details",
            }
        ]
    return blocking


def verdict(
    returncode: int,
    stdout: str,
    root: Path,
    *,
    expected_type: str = "spec",
    allow_empty: bool = False,
) -> tuple[str, dict | None]:
    try:
        report = json.loads(stdout)
        items = report["items"]
        totals = report["summary"]["totals"]
        selected = Path(report["root"]["path"]).resolve()
        if selected != Path(root).resolve() or not isinstance(items, list):
            return "tool", report
        if not items and not allow_empty:
            return "tool", report
        if any(
            item.get("type") != expected_type
            or type(item.get("valid")) is not bool
            or blocking_issues(item) is None
            for item in items
        ):
            return "tool", report
        raw_failed = sum(not item["valid"] for item in items)
        if totals != {
            "items": len(items),
            "passed": len(items) - raw_failed,
            "failed": raw_failed,
        }:
            return "tool", report
        failed = sum(bool(blocking_issues(item)) for item in items)
        if failed:
            return "invalid", report
        expected_rc = 1 if raw_failed else 0
        return ("ok" if returncode == expected_rc else "tool"), report
    except (ValueError, TypeError, KeyError, AttributeError):
        return "tool", None


def run_validation(
    mode: str,
    *,
    change_id: str | None = None,
    root: Path | None = None,
) -> int:
    cwd = (root or Path.cwd()).resolve()
    expected_type = "spec" if mode == "specs" else "change"
    allow_empty = mode == "changes"

    if mode == "changes":
        changes_dir = cwd / "openspec" / "changes"
        active = [
            p
            for p in (changes_dir.iterdir() if changes_dir.is_dir() else [])
            if p.is_dir() and p.name != "archive"
        ]
        if not active:
            print("OpenSpec: no active changes to validate")
            return 0

    cmd = build_command(mode, change_id)
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print(
            f"OpenSpec validator could not run or complete (tool/setup failure): "
            f"{type(error).__name__}",
            file=sys.stderr,
        )
        return 2

    status, report = verdict(
        result.returncode,
        result.stdout,
        cwd,
        expected_type=expected_type,
        allow_empty=allow_empty,
    )
    if status == "ok":
        label = "specs" if mode == "specs" else "changes"
        print(f"OpenSpec: {len(report['items'])} {label} passed")
        return 0
    if status == "invalid":
        print(
            f"OpenSpec {mode} validation failed (invalid or drifted items):",
            file=sys.stderr,
        )
        for item in report["items"]:
            issues = blocking_issues(item)
            if issues:
                filtered = dict(item, issues=issues)
                print(json.dumps(filtered, ensure_ascii=False), file=sys.stderr)
        return 1

    print(
        "OpenSpec validator could not run or complete (tool/setup failure); "
        "no valid verdict for this checkout.",
        file=sys.stderr,
    )
    for output in (result.stdout, result.stderr):
        if output.strip():
            print(output.strip(), file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pinned OpenSpec 2.x validator")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--specs", action="store_true", help="Validate canonical specs (default)")
    group.add_argument("--changes", action="store_true", help="Validate active changes")
    group.add_argument("--change", metavar="ID", help="Validate a single change")
    args = parser.parse_args(argv)

    if args.changes:
        return run_validation("changes")
    if args.change:
        return run_validation("change", change_id=args.change)
    return run_validation("specs")


if __name__ == "__main__":
    raise SystemExit(main())
