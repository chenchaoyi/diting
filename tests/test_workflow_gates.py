"""Unit tests for repository workflow and OpenSpec 2.x gate scripts.

Covers:
- `scripts/openspec_check.py`: distinguishes real spec/change errors (exit 1)
  from tool/launcher failures (exit 2), exempts only the legacy >500-char prose
  length warning, and accepts clean / legacy-warning-only reports.
- `scripts/workflow_guard.py`: verifies AGENTS.md canonical file, thin
  CLAUDE.md / GEMINI.md pointers, and cross-harness OpenSpec 2.x skills.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_script_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


openspec_check = _load_script("openspec_check")
workflow_guard = _load_script("workflow_guard")


# ---------- openspec_check.py ----------


def _make_report(root: Path, items: list[dict]) -> str:
    failed = sum(not item["valid"] for item in items)
    return json.dumps(
        {
            "root": {"path": str(root)},
            "items": items,
            "summary": {
                "totals": {
                    "items": len(items),
                    "passed": len(items) - failed,
                    "failed": failed,
                }
            },
        }
    )


def test_openspec_verdict_passes_when_all_valid(tmp_path: Path) -> None:
    stdout = _make_report(
        tmp_path,
        [{"id": "cli", "type": "spec", "valid": True, "issues": []}],
    )
    status, _ = openspec_check.verdict(0, stdout, tmp_path)
    assert status == "ok"


def test_openspec_verdict_exempts_legacy_length_warning_only(tmp_path: Path) -> None:
    stdout = _make_report(
        tmp_path,
        [
            {
                "id": "analyze",
                "type": "spec",
                "valid": False,
                "issues": [
                    {
                        "level": "WARNING",
                        "path": "requirements[0]",
                        "message": openspec_check.LEGACY_PROSE_LEN_WARNING,
                    }
                ],
            }
        ],
    )
    status, _ = openspec_check.verdict(1, stdout, tmp_path)
    assert status == "ok"


def test_openspec_verdict_exempts_prefixed_change_length_warning(tmp_path: Path) -> None:
    stdout = _make_report(
        tmp_path,
        [
            {
                "id": "remote-live-av",
                "type": "change",
                "valid": False,
                "issues": [
                    {
                        "level": "WARNING",
                        "path": "remote-live-av/spec.md",
                        "message": 'ADDED "Something": ' + openspec_check.LEGACY_PROSE_LEN_WARNING,
                    }
                ],
            }
        ],
    )
    status, _ = openspec_check.verdict(1, stdout, tmp_path, expected_type="change")
    assert status == "ok"


def test_openspec_verdict_blocks_placeholder_purpose_warning(tmp_path: Path) -> None:
    stdout = _make_report(
        tmp_path,
        [
            {
                "id": "new-cap",
                "type": "spec",
                "valid": False,
                "issues": [
                    {
                        "level": "WARNING",
                        "path": "overview",
                        "message": "Purpose section is still a placeholder",
                    }
                ],
            }
        ],
    )
    status, _ = openspec_check.verdict(1, stdout, tmp_path)
    assert status == "invalid"


def test_openspec_verdict_flags_launcher_or_root_mismatch_as_tool_failure(
    tmp_path: Path,
) -> None:
    assert openspec_check.verdict(1, "npx failed: EAI_AGAIN", tmp_path)[0] == "tool"
    other = tmp_path / "other"
    other.mkdir()
    stdout = _make_report(
        other,
        [{"id": "cli", "type": "spec", "valid": True, "issues": []}],
    )
    assert openspec_check.verdict(0, stdout, tmp_path)[0] == "tool"


# ---------- workflow_guard.py ----------


def test_workflow_guard_passes_on_real_repo() -> None:
    assert workflow_guard.check_repo(REPO_ROOT) == []


def test_workflow_guard_catches_fat_pointer_and_missing_skills(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# canonical\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("@AGENTS.md\n## Extra Section\n", encoding="utf-8")
    (tmp_path / "GEMINI.md").write_text("missing import\n", encoding="utf-8")

    errors = workflow_guard.check_repo(tmp_path)
    joined = "\n".join(errors)
    assert "CLAUDE.md must not define '## ' sections" in joined
    assert "GEMINI.md must import @AGENTS.md" in joined
    assert "missing OpenSpec skill: .agents/skills/openspec/SKILL.md" in joined
