"""Quality & architecture gate tests (`scripts/workflow_guard.py`, `scripts/openspec_check.py`,
`helper/build.sh`, and repo-wide POSIX shell safety)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
_GUARD_PATH = REPO_ROOT / "scripts" / "workflow_guard.py"
_OPENSPEC_PATH = REPO_ROOT / "scripts" / "openspec_check.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_guard():
    return _load_module("workflow_guard", _GUARD_PATH)


def _load_openspec():
    return _load_module("openspec_check", _OPENSPEC_PATH)


def _write_proposal(root: Path, change_id: str, body: str) -> Path:
    p = root / "openspec" / "changes" / change_id / "proposal.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    return p


def test_proposal_surfaces_passes_when_all_six_surfaces_declared(tmp_path: Path):
    guard = _load_guard()
    _write_proposal(
        tmp_path,
        "demo-change",
        """# Change: Demo

## Why
Test.

## Surfaces
- CLI: unchanged
- TUI: unchanged
- Daemon: adds status file
- Menu Bar: reads status file
- Relay: not applicable
- Mobile: displays status
""",
    )
    assert guard.check_proposal_surfaces(tmp_path) == []


def test_proposal_surfaces_supports_chinese_aliases(tmp_path: Path):
    guard = _load_guard()
    _write_proposal(
        tmp_path,
        "zh-change",
        """# 变更

## 受影响端面
- 命令行：新增子命令
- 终端界面：不适用
- 守护服务：常驻运行
- 菜单栏：状态一瞥
- 中继：不适用
- 移动端：双环境展示
""",
    )
    assert guard.check_proposal_surfaces(tmp_path) == []


def test_proposal_surfaces_rejects_missing_section(tmp_path: Path):
    guard = _load_guard()
    _write_proposal(tmp_path, "missing-sec", "# Change\n\n## Why\nNo surfaces.\n")
    errs = guard.check_proposal_surfaces(tmp_path)
    assert len(errs) == 1
    assert "missing `## Surfaces` section" in errs[0]


@pytest.mark.parametrize("omitted", ["CLI", "TUI", "Daemon", "Menu Bar", "Relay", "Mobile"])
def test_proposal_surfaces_rejects_any_omitted_surface(tmp_path: Path, omitted: str):
    guard = _load_guard()
    all_lines = {
        "CLI": "- CLI: ok",
        "TUI": "- TUI: ok",
        "Daemon": "- Daemon: ok",
        "Menu Bar": "- Menu Bar: ok",
        "Relay": "- Relay: ok",
        "Mobile": "- Mobile: ok",
    }
    body = "## Surfaces\n" + "\n".join(
        line for name, line in all_lines.items() if name != omitted
    )
    _write_proposal(tmp_path, "partial-change", body)
    errs = guard.check_proposal_surfaces(tmp_path)
    assert len(errs) == 1
    assert omitted in errs[0]


def test_proposal_surfaces_skips_deferred_and_archived_proposals(tmp_path: Path):
    guard = _load_guard()
    _write_proposal(
        tmp_path,
        "old-deferred",
        "## Status\n\nDeferred on 2026-10-20.\n\n## Why\nLater.\n",
    )
    archived = tmp_path / "openspec" / "changes" / "archive" / "old-done" / "proposal.md"
    archived.parent.mkdir(parents=True, exist_ok=True)
    archived.write_text("# Old\n\n## Why\nDone.\n", encoding="utf-8")

    assert guard.check_proposal_surfaces(tmp_path) == []


def test_openspec_verdict_passes_when_all_valid(tmp_path: Path):
    oc = _load_openspec()
    payload = json.dumps(
        {
            "root": {"path": str(tmp_path)},
            "items": [{"id": "cli", "type": "spec", "valid": True, "issues": []}],
            "summary": {"totals": {"items": 1, "passed": 1, "failed": 0}},
        }
    )
    status, report = oc.verdict(0, payload, tmp_path, expected_type="spec")
    assert status == "ok"
    assert report is not None and len(report["items"]) == 1


def test_openspec_verdict_exempts_legacy_length_warning_only(tmp_path: Path):
    oc = _load_openspec()
    payload = json.dumps(
        {
            "root": {"path": str(tmp_path)},
            "items": [
                {
                    "id": "cli",
                    "type": "spec",
                    "valid": False,
                    "issues": [
                        {
                            "level": "WARNING",
                            "path": "requirements[0]",
                            "message": oc.LEGACY_PROSE_LEN_WARNING,
                        }
                    ],
                }
            ],
            "summary": {"totals": {"items": 1, "passed": 0, "failed": 1}},
        }
    )
    status, _ = oc.verdict(1, payload, tmp_path, expected_type="spec")
    assert status == "ok"


def test_openspec_verdict_exempts_prefixed_change_length_warning(tmp_path: Path):
    oc = _load_openspec()
    payload = json.dumps(
        {
            "root": {"path": str(tmp_path)},
            "items": [
                {
                    "id": "my-change",
                    "type": "change",
                    "valid": False,
                    "issues": [
                        {
                            "level": "WARNING",
                            "path": "specs/cli/spec.md",
                            "message": f'ADDED "Foo": {oc.LEGACY_PROSE_LEN_WARNING}',
                        }
                    ],
                }
            ],
            "summary": {"totals": {"items": 1, "passed": 0, "failed": 1}},
        }
    )
    status, _ = oc.verdict(1, payload, tmp_path, expected_type="change")
    assert status == "ok"


def test_openspec_verdict_blocks_placeholder_purpose_warning(tmp_path: Path):
    oc = _load_openspec()
    payload = json.dumps(
        {
            "root": {"path": str(tmp_path)},
            "items": [
                {
                    "id": "cli",
                    "type": "spec",
                    "valid": False,
                    "issues": [
                        {
                            "level": "WARNING",
                            "path": "purpose",
                            "message": "Purpose section appears to contain placeholder text",
                        }
                    ],
                }
            ],
            "summary": {"totals": {"items": 1, "passed": 0, "failed": 1}},
        }
    )
    status, _ = oc.verdict(1, payload, tmp_path, expected_type="spec")
    assert status == "invalid"


def test_openspec_verdict_flags_launcher_or_root_mismatch_as_tool_failure(tmp_path: Path):
    oc = _load_openspec()
    status_bad_json, _ = oc.verdict(1, "npm ERR! network", tmp_path)
    assert status_bad_json == "tool"

    other_root = tmp_path / "other"
    other_root.mkdir()
    payload = json.dumps(
        {
            "root": {"path": str(other_root)},
            "items": [{"id": "cli", "type": "spec", "valid": True, "issues": []}],
            "summary": {"totals": {"items": 1, "passed": 1, "failed": 0}},
        }
    )
    status_root_mismatch, _ = oc.verdict(0, payload, tmp_path)
    assert status_root_mismatch == "tool"


def test_workflow_guard_passes_on_real_repo():
    guard = _load_guard()
    assert guard.check_repo(REPO_ROOT) == []


def test_workflow_guard_catches_fat_pointer_and_missing_skills(tmp_path: Path):
    guard = _load_guard()
    (tmp_path / "AGENTS.md").write_text("# Canonical rules\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text(
        "@AGENTS.md\n## Extra section not allowed\n",
        encoding="utf-8",
    )
    (tmp_path / "GEMINI.md").write_text(
        "\n".join(["@AGENTS.md"] + [f"line {i}" for i in range(12)]),
        encoding="utf-8",
    )
    errs = guard.check_repo(tmp_path)
    assert any("CLAUDE.md must not define '## ' sections" in e for e in errs)
    assert any("GEMINI.md has" in e for e in errs)
    assert any("missing OpenSpec skill" in e for e in errs)


def test_helper_build_script_syntax_and_atomic_relink_guards() -> None:
    build_sh = REPO_ROOT / "helper/build.sh"
    proc = subprocess.run(["bash", "-n", str(build_sh)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    text = build_sh.read_text(encoding="utf-8")
    assert '[ Info.plist -nt "$BIN_PATH" ]' in text
    assert 'STAGE="${BUNDLE}.tmp.$$"' in text
    assert "trap cleanup_stage EXIT" in text


def test_no_posix_exec_inline_env_assignment_across_repo() -> None:
    """Class-wide static guard (`举一反三`): POSIX `/bin/sh` treats `exec VAR=val cmd`
    as `execve("VAR=val", ...)` (`exec: DITING_LANG=en: not found`). Forbid inline
    environment assignments immediately after `exec` across installer, Swift sources,
    shell scripts, and GitHub workflows."""
    bad_exec_re = re.compile(r"\bexec\s+[A-Za-z_][A-Za-z0-9_]*=")
    scan_paths = [
        REPO_ROOT / "install.sh",
        REPO_ROOT / "Makefile",
        *sorted((REPO_ROOT / "helper/Sources").rglob("*.swift")),
        *sorted((REPO_ROOT / "src/diting").rglob("*.py")),
        *sorted((REPO_ROOT / "scripts").glob("*.sh")),
        *sorted((REPO_ROOT / "scripts").glob("*.py")),
        *sorted((REPO_ROOT / ".github/workflows").glob("*.yml")),
    ]
    for path in scan_paths:
        text = path.read_text(encoding="utf-8")
        assert not bad_exec_re.search(text), f"forbidden `exec VAR=val` found in {path}"
