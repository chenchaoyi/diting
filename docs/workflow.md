# diting Workflow

How a change to diting gets from idea to merged. Short version:
new branch → propose change (with `## Surfaces`) → implement + tests +
regression guards → `make check` → archive in the same PR → CI → squash-merge.
Skip any step and the PR doesn't get merged.

> **EN ↔ ZH parity**: this guide has a Chinese translation at
> [`docs/zh/workflow.md`](zh/workflow.md). Any edit to one MUST land
> with a matching edit to the other in the same PR.

## Branch layout — new branch is mandatory

Every change MUST land on a branch — no direct commits to `main`.
Cut the branch from latest `main`:

| Prefix | Use for |
|---|---|
| `feature/<name>` | new capability or extension |
| `fix/<name>` | bug fix |
| `refactor/<name>` | internal cleanup, no observable behaviour change |
| `chore/<name>` | tooling / deps / doc-only changes outside `openspec/` |

Branch names are short, descriptive, kebab-case (`feature/eddystone-decoder`,
`fix/airpods-modal-crash`). The PR template (`.github/pull_request_template.md`)
asks you to confirm the branch was cut from latest `main`; reviewers
will check.

Hot fixes to a broken `main` use `fix/`, not direct push. The
shorter the branch's life, the better — long-lived feature branches
mean painful rebases.

## Per-change spec workflow (OpenSpec 2.x)

Every behaviour-affecting branch carries an OpenSpec change validated
against pinned `@fission-ai/openspec@2.2.0` (`python3 scripts/openspec_check.py`).
Cross-harness skills live under `.agents/skills/openspec*` and
`.claude/skills/openspec*`.

### 1. Propose

Use the `openspec-propose` skill or run:

```bash
npx --yes @fission-ai/openspec@2.2.0 new change <kebab-name>
```

Each change has four files:

| File | Content |
|---|---|
| `proposal.md` | **Why** + **What Changes** + **`## Surfaces`** (explicit status for `CLI`, `TUI`, `Daemon`, `Menu Bar`, `Relay`, `Mobile` — enforced by `./scripts/check-design.sh`) + **Impact** |
| `design.md` | Decisions, rejected alternatives, risks |
| `tasks.md` | Implementation checklist (never include PR/CI/merge/manual-QA checkboxes) |
| `specs/<capability>/spec.md` | Spec **delta** — `### ADDED Requirement: ...`, `### MODIFIED Requirement: ...`, `### REMOVED Requirement: ...` |

### 2. Implement & verify

Tick `tasks.md` items as implementation lands. Update `tests/TESTING.md`
and `docs/zh/TESTING.md` before writing tests, run mutation sanity on
new guards, and run `make check` locally before pushing. If the change
touches `src/diting/companion/protocol/` or shared BLE/OUI tables, run
`make sync-mobile` to sync `../diting-mobile` and run Dart conformance tests.

### 3. Archive (in the same PR)

Once all `tasks.md` items are checked and validated, archive the change
**inside the same PR** before merge (`./scripts/check-design.sh` blocks
PRs that leave a fully-checked change unarchived):

```bash
npx --yes @fission-ai/openspec@2.2.0 archive <change-name> --yes
```

This applies `ADDED` / `MODIFIED` / `REMOVED` deltas into canonical
`openspec/specs/<capability>/spec.md` and moves the change directory to
`openspec/changes/archive/<YYYY-MM-DD>-<change-name>/`.

### 4. PR, CI & Merge

Open the PR with `gh pr create --body-file <path>`, fill out `## Surfaces`,
`## Regression Guard & Class-Wide Sweep` (for bugfixes), and `## Acceptance`.
Once all required CI checks pass, squash-merge (`gh pr merge --squash --delete-branch`)
and fast-forward local `main`.

## Capability vs change

- **Capability** = a long-lived behaviour contract. Lives at
  `openspec/specs/<capability>/spec.md`. Doesn't go away when a
  change lands; it gets updated.
- **Change** = a discrete unit of work. Has start (`proposal.md`)
  and end (archive entry) timestamps. Multiple changes can update
  the same capability over time.

Capabilities currently in the index live in `openspec/README.md`.

## Tests

Three layers, all in CI:

| Layer | Tool | Location |
|---|---|---|
| Unit | pytest | `tests/test_<module>.py` |
| TUI smoke | pytest + Textual `app.run_test` | `tests/test_tui_smoke.py` |
| Snapshot regression | `scripts/tui_snapshot.py --mode regression` | `snapshot-output/` |

The `live_*` snapshot scenarios (`--mode explore`) are real-Mac only
and not part of CI.

### Test design discipline

### Bug-to-Guard & Class-Wide Sweep (required on every bug fix)

Fixing a single symptom is not done. Whenever an existing defect is
found during iteration, audit, or live testing:

1. **Targeted regression guard + mutation sanity**: Write a minimal test
   that reproduces the bug and deliberately break the fix once to verify
   the test actually fails on regression.
2. **Class-wide pattern sweep**: Name the underlying defect pattern (e.g.
   missing TCC state branch, naive ISO timestamp comparison, unescaped
   XML attribute, untranslated human CLI error) and grep/audit the
   codebase — plus sibling surfaces in `diting-mobile` where applicable —
   for every analogous call site. Fix all matching instances together.
3. **Parameterized / invariant guard**: Upgrade the test from a one-off
   example into a parameterized matrix or structural invariant so the
   entire defect class is permanently blocked.
4. **Record in the PR**: Fill out `## Regression Guard & Class-Wide Sweep`
   in the PR body; release test reports aggregate these guards.

`tests/TESTING.md` is the **canonical test plan** — every automated
test corresponds to a row in that document. When you touch a test
surface, the order is:

1. Update `tests/TESTING.md` first (EN + the `docs/zh/TESTING.md`
   mirror) — describe the new / changed scenario in prose.
2. Translate the prose into a pytest case.
3. Run the case, watch it fail, write the production code, run
   again, watch it pass.

Adding a test without updating `tests/TESTING.md` is a documented
review-block.

### Spec → test mapping

Each capability under `openspec/specs/<name>/spec.md` SHALL have a
matching test file (or section within an existing file). When a
spec adds a Requirement with a Scenario, that Scenario SHALL show
up as a test case. The reverse is also true: a test case that
asserts behaviour not in any spec is a smell — either the behaviour
deserves a spec (file an `openspec/changes/document-<capability>`)
or the test is over-specifying.

### Self-test before push

Strict gating before the PR opens, in this exact order:

```bash
uv run pytest                                                    # 0 failures
uv run python scripts/tui_snapshot.py --mode regression          # 0 assertion failures
openspec validate --specs --strict                               # 15/15 pass
openspec validate <your-change> --strict                         # active change passes
```

If any of these fails, the PR does not open. CI runs all four;
running locally first saves a CI cycle.

### Subagent for test execution

Use `/opsx:test` (Claude Code slash command) to delegate the full
self-test to a sub-agent. It runs all four gates above, captures
output, and reports a pass / fail summary back to the main thread
without polluting the parent context with test logs. Useful when
the test run is long or when you want the parent agent to keep
working while tests cook.

## Local commands

```bash
uv run pytest                                              # full unit + smoke suite
uv run python scripts/tui_snapshot.py --mode regression    # synthetic regression
uv run python scripts/tui_snapshot.py --mode explore       # real env, /tui-audit
openspec validate --specs --strict                         # canonical specs
openspec list                                              # active changes
openspec view                                              # dashboard
```

## Developer flow vs end-user install

There are two paths to a working `diting`, and contributors should
know which one they're testing at any moment:

- **Developer flow** (this guide). `git clone` + `uv sync` + `make
  helper` + `uv run diting`. Picks up the in-repo
  `helper/diting-tianer.app` automatically (priority in
  `find_helper()`'s search order). Always the right path when
  you're iterating on diting itself.
- **End-user install**. The curl-bash one-liner from the README
  (`install.sh`) downloads a PyInstaller-frozen binary plus a copy
  of the helper bundle into `~/.local/share/diting/` and
  `~/Library/Application Support/diting/`. This is what users get.

The two coexist on the same machine without interference. The
release-cutting steps for the end-user path live in
[`docs/RELEASE.md`](RELEASE.md).

## CHANGELOG + bilingual docs

`CHANGELOG.md` keeps user-facing release notes (English). As of
**v0.9.0** this file is maintained **at release time only**, not
per-PR — the OpenSpec archive under `openspec/changes/archive/`
already captures the per-change "what / why / how", so the
CHANGELOG's job narrows to a release-notes derivative:

- During development, **do NOT add `[Unreleased]` bullets in your
  PR.** The OpenSpec proposal's `## What Changes` section is the
  canonical record of what the PR ships.
- When cutting a version (`chore/release-vX.Y.Z` branch), the
  release PR converts the proposals archived since the last tag
  into a single grouped section (`### Added` / `### Changed` /
  `### Fixed` / `### Removed`). Title the section with the version
  number + date.
- The Chinese mirror at `docs/zh/CHANGELOG.md` SHALL be updated in
  the **release PR**, not earlier.

Why the change: per-PR CHANGELOG updates were duplicating the
OpenSpec proposal narrative, with the maintenance cost falling on
every contributor for every PR. The single source of truth is the
archive; CHANGELOG is its release-time projection.

### Bilingual rule (EN ↔ ZH parity)

diting ships a Chinese audience as a first-class concern; a
change that drops Chinese coverage is incomplete. In a single PR:

- Every `i18n.py` EN-key edit MUST update the matching ZH value.
- Every `docs/<file>.md` edit MUST land with a matching
  `docs/zh/<file>.md` edit (existing files: `README.md`, `TESTING.md`,
  `HELPER.md`, `workflow.md`, …). **`CHANGELOG.md` is no longer in
  this list** as of v0.9.0 — see the section above for the
  release-only policy.
- Every README user-visible section change MUST land with a matching
  `docs/zh/README.md` edit.
- New help/basics modal copy MUST be added to BOTH `_ZH` and the
  EN source on the same line — the file structure makes this
  natural.

The PR template's "Docs" section asks you to confirm parity; CI
does not currently lint for it but reviewers will. A follow-on
`feature/lint-bilingual-parity` change can automate the check.

## When to NOT use the OpenSpec flow

- Pure CHANGELOG, README, screenshot edits → `chore/` branch is fine,
  no `openspec/changes/` entry needed.
- Hot-fix to broken CI → `fix/` branch, prioritise the green build;
  if the fix encodes a contract worth preserving, file a follow-on
  `document-<capability>` change after the fact.
- Experimental spike scripts under `/tmp/` or `scripts/<name>_spike.py`
  — these are not contracts. Promote to a real capability + spec when
  the experiment graduates.
