"""Tests for Stage 0 workflow gates (`scripts/workflow_guard.py`)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_GUARD_PATH = Path(__file__).resolve().parent.parent / "scripts" / "workflow_guard.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("workflow_guard", _GUARD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
