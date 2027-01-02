#!/usr/bin/env bash
# diting (wifiscope) design, workflow, docs-parity, and OpenSpec gate.
# Lightweight check inspired by gtmux/scripts/check-design.sh.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

fail=0

echo "==> 1/7 workflow guard (AGENTS.md + thin pointers + OpenSpec 2.x skills)"
python3 scripts/workflow_guard.py "$REPO_ROOT" || fail=1

echo "==> 2/7 pinned OpenSpec 2.2.0 validation (specs + active changes)"
python3 scripts/openspec_check.py --specs || fail=1
python3 scripts/openspec_check.py --changes || fail=1

echo "==> 3/7 OpenSpec change hygiene (same-PR archive + no workflow checkboxes)"
python3 - <<'PY' || fail=1
import re
import sys
from pathlib import Path

changes_dir = Path("openspec/changes")
errors: list[str] = []
bad_task_re = re.compile(
    r"^\s*-\s*\[[ xX~]\]\s+.*\b(open\s+(a\s+)?pr|wait\s+for\s+ci|merge\s+(the\s+)?pr|merge\s+after)\b",
    re.IGNORECASE,
)

if changes_dir.is_dir():
    for change in sorted(changes_dir.iterdir()):
        if not change.is_dir() or change.name == "archive":
            continue
        tasks = change / "tasks.md"
        if not tasks.is_file():
            continue
        lines = tasks.read_text(encoding="utf-8", errors="replace").splitlines()
        checked = sum(1 for ln in lines if re.match(r"^\s*-\s*\[[xX]\]\s+", ln))
        unchecked = sum(1 for ln in lines if re.match(r"^\s*-\s*\[\s\]\s+", ln))
        if checked > 0 and unchecked == 0:
            errors.append(
                f"{tasks}: all {checked} tasks are checked — archive in this PR "
                f"(`openspec archive {change.name} --yes`)"
            )
        for lineno, ln in enumerate(lines, start=1):
            if bad_task_re.search(ln):
                errors.append(
                    f"{tasks}:{lineno}: do not put PR/CI/merge steps as tasks.md checkboxes: {ln.strip()}"
                )

if errors:
    for err in errors:
        print(f"openspec-hygiene: {err}", file=sys.stderr)
    sys.exit(1)
print("openspec-hygiene: OK")
PY

echo "==> 4/7 EN <-> ZH docs parity"
python3 - <<'PY' || fail=1
import sys
from pathlib import Path

SOLO_EN = {
    "docs/TROUBLESHOOTING.md",
}

errors: list[str] = []

for solo in sorted(SOLO_EN):
    if not Path(solo).is_file():
        errors.append(f"stale SOLO_EN entry (file missing): {solo}")

for path in sorted(Path("docs").glob("*.md")):
    rel = path.as_posix()
    if rel in SOLO_EN:
        continue
    zh = Path("docs/zh") / path.name
    if not zh.is_file():
        errors.append(f"missing Chinese mirror for {rel}: expected {zh.as_posix()}")

for path in sorted(Path("docs/explainers").glob("*.md")):
    zh = Path("docs/zh/explainers") / path.name
    if not zh.is_file():
        errors.append(f"missing Chinese mirror for {path.as_posix()}: expected {zh.as_posix()}")

for root_doc in ("README.md", "CHANGELOG.md", "DEVELOPMENT.md"):
    zh = Path("docs/zh") / root_doc
    if Path(root_doc).is_file() and not zh.is_file():
        errors.append(f"missing Chinese mirror for {root_doc}: expected {zh.as_posix()}")

if Path("tests/TESTING.md").is_file() and not Path("docs/zh/TESTING.md").is_file():
    errors.append("missing Chinese mirror for tests/TESTING.md: expected docs/zh/TESTING.md")

if errors:
    for err in errors:
        print(f"docs-parity: {err}", file=sys.stderr)
    sys.exit(1)
print("docs-parity: OK")
PY

echo "==> 5/7 companion-protocol manifest integrity"
python3 - <<'PY' || fail=1
import hashlib
import json
import sys
from pathlib import Path

proto_dir = Path("src/diting/companion/protocol")
manifest_path = proto_dir / "manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
artifacts = manifest.get("artifacts", {})
errors: list[str] = []

if not artifacts:
    errors.append("manifest.json has no artifacts")
for rel, expected in sorted(artifacts.items()):
    target = proto_dir / rel
    if not target.is_file():
        errors.append(f"missing protocol artifact listed in manifest: {rel}")
        continue
    actual = hashlib.sha256(target.read_bytes()).hexdigest()
    expected_hash = expected.get("sha256") if isinstance(expected, dict) else expected
    if actual != expected_hash:
        errors.append(f"sha256 drift in {rel}: manifest={expected_hash} actual={actual}")

if errors:
    for err in errors:
        print(f"protocol-manifest: {err}", file=sys.stderr)
    sys.exit(1)
print(f"protocol-manifest: OK ({len(artifacts)} artifacts verified)")
PY

echo "==> 6/7 layered test architecture & TESTING.md coverage gate"
python3 scripts/check_test_architecture.py || fail=1

echo "==> 7/7 calm-UX monochrome hierarchy, consumer copy & notification posture gate"
python3 scripts/check_calm_ux.py || fail=1

if [ "$fail" -ne 0 ]; then
  echo "check-design: FAILED" >&2
  exit 1
fi
echo "check-design: ALL PASSED"
