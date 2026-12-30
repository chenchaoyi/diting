#!/usr/bin/env python3
"""Enforce harness-agnostic repo instructions (AGENTS.md) and cross-harness OpenSpec 2.x skills."""

from __future__ import annotations

from pathlib import Path
import re
import sys

REQUIRED_POINTERS = ("CLAUDE.md", "GEMINI.md")
MAX_POINTER_LINES = 10
REQUIRED_OPENSPEC_SKILLS = (
    "openspec",
    "openspec-propose",
    "openspec-apply-change",
    "openspec-archive-change",
    "openspec-explore",
    "openspec-sync-specs",
)
REQUIRED_OPENSPEC_REFERENCES = (
    "answers.md",
    "where-things-stand.md",
    "without-skills.md",
)
SKILL_ROOTS = (".agents/skills", ".claude/skills")

# Six cross-ecosystem surfaces every active (non-deferred) OpenSpec proposal
# must address in its `## Surfaces` section to prevent cross-surface drift.
REQUIRED_SURFACES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CLI", re.compile(r"\bcli\b|命令行", re.IGNORECASE)),
    ("TUI", re.compile(r"\btui\b|终端界面", re.IGNORECASE)),
    ("Daemon", re.compile(r"\bdaemon\b|守护", re.IGNORECASE)),
    ("Menu Bar", re.compile(r"menu\s*bar|menubar|菜单栏", re.IGNORECASE)),
    ("Relay", re.compile(r"\brelay\b|中继", re.IGNORECASE)),
    ("Mobile", re.compile(r"\bmobile\b|手机|移动端", re.IGNORECASE)),
)
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")


def _extract_h2_section(text: str, heading_pattern: re.Pattern[str]) -> str | None:
    """Return the body of the first `## ` section whose title matches."""
    lines = text.splitlines()
    capturing = False
    buf: list[str] = []
    for ln in lines:
        m = _HEADING_RE.match(ln)
        if m:
            if capturing:
                break
            if heading_pattern.search(m.group(1)):
                capturing = True
            continue
        if capturing:
            buf.append(ln)
    return "\n".join(buf) if capturing else None


def check_proposal_surfaces(root: Path) -> list[str]:
    """Require active, non-deferred OpenSpec proposals to declare `## Surfaces`
    covering all six product surfaces (`CLI`, `TUI`, `Daemon`, `Menu Bar`,
    `Relay`, `Mobile`)."""
    errors: list[str] = []
    changes_dir = root / "openspec" / "changes"
    if not changes_dir.is_dir():
        return errors

    status_re = re.compile(r"^(status|状态)$", re.IGNORECASE)
    surfaces_re = re.compile(r"^(surfaces|端面|受影响端面)$", re.IGNORECASE)

    for change in sorted(changes_dir.iterdir()):
        if not change.is_dir() or change.name == "archive":
            continue
        proposal = change / "proposal.md"
        if not proposal.is_file():
            continue
        text = proposal.read_text(encoding="utf-8", errors="replace")
        status_body = _extract_h2_section(text, status_re)
        if status_body and re.search(r"\bdeferred\b|已搁置|暂缓", status_body, re.IGNORECASE):
            continue
        rel = proposal.relative_to(root).as_posix()
        sec = _extract_h2_section(text, surfaces_re)
        if sec is None or not sec.strip():
            errors.append(
                f"{rel}: missing `## Surfaces` section listing all 6 surfaces "
                "(CLI, TUI, Daemon, Menu Bar, Relay, Mobile)"
            )
            continue
        missing = [name for name, pat in REQUIRED_SURFACES if not pat.search(sec)]
        if missing:
            errors.append(
                f"{rel}: `## Surfaces` is missing surface(s): {', '.join(missing)}"
            )
    return errors


def check_repo(root: Path) -> list[str]:
    errors: list[str] = []
    agents = root / "AGENTS.md"
    if agents.is_symlink():
        errors.append("AGENTS.md must be a regular file, not a symbolic link")
    elif not agents.is_file():
        errors.append("AGENTS.md is missing (canonical repo instructions)")
    elif not agents.read_text(encoding="utf-8", errors="replace").strip():
        errors.append("AGENTS.md is empty")

    for name in REQUIRED_POINTERS:
        p = root / name
        if p.is_symlink():
            errors.append(
                f"{name} must be a thin regular-file @AGENTS.md pointer, not a symbolic link"
            )
            continue
        if not p.is_file():
            errors.append(f"{name} is missing (expected thin @AGENTS.md import pointer)")
            continue
        lines = [
            ln.strip()
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        if "@AGENTS.md" not in lines:
            errors.append(f"{name} must import @AGENTS.md on its own line")
        if len(lines) > MAX_POINTER_LINES:
            errors.append(
                f"{name} has {len(lines)} non-empty lines (max {MAX_POINTER_LINES}); "
                "keep rules in AGENTS.md"
            )
        if any(ln.startswith("## ") for ln in lines):
            errors.append(
                f"{name} must not define '## ' sections; keep substantive rules in AGENTS.md"
            )

    for skill_root in SKILL_ROOTS:
        for skill in REQUIRED_OPENSPEC_SKILLS:
            skill_dir = root / skill_root / skill
            skill_file = skill_dir / "SKILL.md"
            if skill_dir.is_symlink() or skill_file.is_symlink():
                errors.append(
                    f"{skill_root}/{skill}/SKILL.md must be a regular file, not a symbolic link"
                )
            elif not skill_file.is_file():
                errors.append(f"missing OpenSpec skill: {skill_root}/{skill}/SKILL.md")
            elif not skill_file.read_text(encoding="utf-8", errors="replace").strip():
                errors.append(f"empty OpenSpec skill: {skill_root}/{skill}/SKILL.md")
        for ref in REQUIRED_OPENSPEC_REFERENCES:
            ref_file = root / skill_root / "openspec" / "references" / ref
            if ref_file.is_symlink():
                errors.append(
                    f"{skill_root}/openspec/references/{ref} must be a regular file, "
                    "not a symbolic link"
                )
            elif (
                not ref_file.is_file()
                or not ref_file.read_text(encoding="utf-8", errors="replace").strip()
            ):
                errors.append(
                    f"missing or empty OpenSpec reference: {skill_root}/openspec/references/{ref}"
                )

    errors.extend(check_proposal_surfaces(root))
    return errors


def main() -> int:
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd().resolve()
    errors = check_repo(root)
    if errors:
        for err in errors:
            print(f"workflow-guard: {err}", file=sys.stderr)
        return 1
    print(
        "workflow-guard: OK — AGENTS.md canonical, CLAUDE.md/GEMINI.md thin pointers, "
        "cross-harness OpenSpec 2.x skills present"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
