#!/usr/bin/env python3
"""Verify diting's six-layer x six-surface test architecture and traceability.

Modeled on gtmux's boundary-layered test governance:
- Layers are defined by verification boundary (`L1` pure logic, `L2` component /
  contract, `L3` runtime integration, `L4` application journeys, `G` quality &
  architecture gates), NOT by programming language.
- Every automated test source across Python (`tests/test_*.py`), Swift Menu Bar
  (`helper/Tests/**/*Tests.swift`), and Cloudflare Worker JS (`relay/test/*.test.js`)
  plus the L4 TUI snapshot harness (`scripts/tui_snapshot.py`) MUST:
  1. declare at least one executable test case / scenario,
  2. classify cleanly into a canonical verification layer and surface, and
  3. be documented in BOTH `tests/TESTING.md` and `docs/zh/TESTING.md`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

VALID_LAYERS = ("L1", "L2", "L3", "L4", "G")
VALID_SURFACES = ("CLI", "TUI", "Daemon", "Menu Bar", "Relay", "Protocol")

REQUIRED_MENUBAR_SWIFT_SUITES = (
    "helper/Tests/DitingMenuBarTests/MenuBarModelAndSnapshotTests.swift",
    "helper/Tests/DitingMenuBarTests/MenuBarLayoutAndTruncationTests.swift",
    "helper/Tests/DitingMenuBarTests/MenuBarControllerIntegrationTests.swift",
)

_PY_TEST_RE = re.compile(r"^\s*(?:async\s+)?def\s+(test_[A-Za-z0-9_]+)\s*\(", re.MULTILINE)
_SWIFT_TEST_RE = re.compile(r"\bfunc\s+(test[A-Za-z0-9_]*)\s*\(")
_JS_TEST_RE = re.compile(r"\b(?:it|test)\s*\(\s*['\"`]")
_SCENARIO_RE = re.compile(r"Scenario\(\s*(?:id|name)\s*=\s*['\"]([A-Za-z0-9_]+)['\"]")


@dataclass(frozen=True)
class TestSuiteEntry:
    path: str
    stack: str
    layer: str
    surfaces: tuple[str, ...]
    case_count: int


def classify_python_suite(name: str) -> tuple[str, tuple[str, ...]]:
    """Assign verification layer and primary surfaces by boundary semantics."""
    if name in {
        "test_i18n.py",
        "test_sanitize.py",
        "test_openspec_check.py",
        "test_workflow_guard.py",
    }:
        return "G", ("CLI", "TUI", "Daemon", "Menu Bar", "Relay")
    if name in {
        "test_tui_snapshot.py",
        "test_install.py",
        "test_homebrew_and_short_install.py",
    }:
        return "L4", ("CLI", "TUI", "Menu Bar")
    if any(
        tok in name
        for tok in (
            "daemon",
            "capture",
            "round1_reliability",
            "round2_reliability",
            "round6_helper_companion_e2e",
            "round7_convergence",
            "v3_audit_convergence",
            "v31_menubar_signing_weekly",
            "menubar_camera_and_daemon_sync",
            "companion_ws",
            "companion_sender",
            "tui_quit_reliability",
            "helper_and_relay",
            "helper_timeout",
        )
    ):
        return "L3", ("Daemon", "Menu Bar", "Protocol", "CLI")
    if any(
        tok in name
        for tok in (
            "cli",
            "tui",
            "splash",
            "setup",
            "update",
            "permission",
            "helper",
            "companion_protocol",
            "stage2_protocol_v4",
        )
    ):
        return "L2", ("CLI", "TUI", "Protocol")
    return "L1", ("CLI", "TUI", "Daemon")


def classify_swift_suite(rel_path: str) -> tuple[str, tuple[str, ...]]:
    if rel_path.endswith("MenuBarModelAndSnapshotTests.swift"):
        return "L1", ("Menu Bar", "Daemon")
    if rel_path.endswith("MenuBarLayoutAndTruncationTests.swift"):
        return "L2", ("Menu Bar",)
    if rel_path.endswith("MenuBarControllerIntegrationTests.swift"):
        return "L3", ("Menu Bar", "CLI", "Daemon")
    return "L2", ("Menu Bar",)


def collect_inventory(repo_root: Path) -> tuple[list[TestSuiteEntry], list[str]]:
    errors: list[str] = []
    entries: list[TestSuiteEntry] = []

    en_plan_path = repo_root / "tests/TESTING.md"
    zh_plan_path = repo_root / "docs/zh/TESTING.md"
    if not en_plan_path.is_file():
        errors.append("missing canonical English test plan: tests/TESTING.md")
        en_plan = ""
    else:
        en_plan = en_plan_path.read_text(encoding="utf-8")
    if not zh_plan_path.is_file():
        errors.append("missing canonical Chinese test plan: docs/zh/TESTING.md")
        zh_plan = ""
    else:
        zh_plan = zh_plan_path.read_text(encoding="utf-8")

    for marker in ("L1", "L2", "L3", "L4", "G", "M"):
        if f"**{marker}" not in en_plan:
            errors.append(f"tests/TESTING.md missing layered architecture definition for {marker}")
        if f"**{marker}" not in zh_plan:
            errors.append(f"docs/zh/TESTING.md missing layered architecture definition for {marker}")

    # 1. Python test suites
    py_files = sorted((repo_root / "tests").glob("test_*.py"))
    if not py_files:
        errors.append("no Python test files found under tests/test_*.py")
    for p in py_files:
        rel = p.relative_to(repo_root).as_posix()
        text = p.read_text(encoding="utf-8")
        count = len(_PY_TEST_RE.findall(text))
        if count == 0:
            errors.append(f"{rel}: contains 0 `def test_*` declarations")
        layer, surfaces = classify_python_suite(p.name)
        entries.append(
            TestSuiteEntry(
                path=rel,
                stack="python:pytest",
                layer=layer,
                surfaces=surfaces,
                case_count=count,
            )
        )
        if p.name not in en_plan:
            errors.append(f"{rel}: undocumented in tests/TESTING.md (AGENTS.md Rule 4)")
        if p.name not in zh_plan:
            errors.append(f"{rel}: undocumented in docs/zh/TESTING.md (AGENTS.md Rule 4)")

    # 2. Swift Menu Bar XCTest suites
    pkg_swift = repo_root / "helper/Package.swift"
    if not pkg_swift.is_file():
        errors.append("missing helper/Package.swift")
    else:
        pkg_text = pkg_swift.read_text(encoding="utf-8")
        for target_name in ("DitingAppCore", "diting-app", "DitingMenuBarTests"):
            if f'"{target_name}"' not in pkg_text:
                errors.append(f"helper/Package.swift missing required target {target_name!r}")

    for req_swift in REQUIRED_MENUBAR_SWIFT_SUITES:
        if not (repo_root / req_swift).is_file():
            errors.append(f"missing required Menu Bar XCTest suite: {req_swift}")

    swift_root = repo_root / "helper/Tests"
    swift_files = sorted(swift_root.rglob("*Tests.swift")) if swift_root.is_dir() else []
    for p in swift_files:
        rel = p.relative_to(repo_root).as_posix()
        text = p.read_text(encoding="utf-8")
        count = len(_SWIFT_TEST_RE.findall(text))
        if count == 0:
            errors.append(f"{rel}: contains 0 `func test*()` XCTest methods")
        layer, surfaces = classify_swift_suite(rel)
        entries.append(
            TestSuiteEntry(
                path=rel,
                stack="swift:xctest",
                layer=layer,
                surfaces=surfaces,
                case_count=count,
            )
        )
        if p.name not in en_plan:
            errors.append(f"{rel}: undocumented in tests/TESTING.md")
        if p.name not in zh_plan:
            errors.append(f"{rel}: undocumented in docs/zh/TESTING.md")

    # 3. Cloudflare Worker Relay vitest suites
    relay_root = repo_root / "relay/test"
    js_files = sorted(relay_root.glob("*.test.js")) if relay_root.is_dir() else []
    if not js_files:
        errors.append("no Cloudflare Worker relay test files found under relay/test/*.test.js")
    for p in js_files:
        rel = p.relative_to(repo_root).as_posix()
        text = p.read_text(encoding="utf-8")
        count = len(_JS_TEST_RE.findall(text))
        if count == 0:
            errors.append(f"{rel}: contains 0 vitest `it(...)`/`test(...)` cases")
        entries.append(
            TestSuiteEntry(
                path=rel,
                stack="js:workerd-vitest",
                layer="L3",
                surfaces=("Relay", "Protocol"),
                case_count=count,
            )
        )
        if p.name not in en_plan:
            errors.append(f"{rel}: undocumented in tests/TESTING.md")
        if p.name not in zh_plan:
            errors.append(f"{rel}: undocumented in docs/zh/TESTING.md")

    # 4. L4 TUI snapshot journey runner
    snap_script = repo_root / "scripts/tui_snapshot.py"
    if not snap_script.is_file():
        errors.append("missing L4 snapshot journey runner: scripts/tui_snapshot.py")
    else:
        snap_text = snap_script.read_text(encoding="utf-8")
        scen_count = len(_SCENARIO_RE.findall(snap_text))
        if scen_count < 16:
            errors.append(f"scripts/tui_snapshot.py: expected >= 16 scenarios, found {scen_count}")
        entries.append(
            TestSuiteEntry(
                path="scripts/tui_snapshot.py",
                stack="python:textual-snapshot",
                layer="L4",
                surfaces=("TUI",),
                case_count=scen_count,
            )
        )

    for entry in entries:
        if entry.layer not in VALID_LAYERS:
            errors.append(f"{entry.path}: invalid layer {entry.layer!r}")
        if not entry.surfaces or any(s not in VALID_SURFACES for s in entry.surfaces):
            errors.append(f"{entry.path}: invalid surfaces {entry.surfaces!r}")

    return entries, errors


def build_summary(entries: list[TestSuiteEntry]) -> dict[str, object]:
    by_layer_files: Counter[str] = Counter()
    by_layer_cases: Counter[str] = Counter()
    by_stack_cases: Counter[str] = Counter()
    for e in entries:
        by_layer_files[e.layer] += 1
        by_layer_cases[e.layer] += e.case_count
        by_stack_cases[e.stack] += e.case_count
    return {
        "total_suites": len(entries),
        "total_static_cases": sum(e.case_count for e in entries),
        "layers": {
            layer: {
                "suites": by_layer_files[layer],
                "static_cases": by_layer_cases[layer],
            }
            for layer in VALID_LAYERS
        },
        "stacks": dict(sorted(by_stack_cases.items())),
        "suites": [asdict(e) for e in entries],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root path",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = parser.parse_args(argv)

    entries, errors = collect_inventory(args.root.resolve())
    summary = build_summary(entries)

    if errors:
        for err in errors:
            print(f"test-architecture: {err}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        layer_str = " · ".join(
            f"{ly}={summary['layers'][ly]['static_cases']} ({summary['layers'][ly]['suites']} suites)"
            for ly in VALID_LAYERS
        )
        stack_str = ", ".join(f"{k}={v}" for k, v in summary["stacks"].items())
        print(
            f"test-architecture: OK ({summary['total_suites']} suites, "
            f"{summary['total_static_cases']} static test declarations; {layer_str}; stacks: {stack_str})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
