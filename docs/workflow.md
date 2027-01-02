<sub>**English** · [中文](zh/workflow.md)</sub>

# diting Workflow

How a change to `diting` moves from idea to merged on `main`:
new branch → OpenSpec proposal (with `## Surfaces`) → tests + implementation +
regression guards → `make check` → archive in the same PR → green CI →
squash-merge.

> **EN ↔ ZH parity**: this guide has a Chinese mirror at
> [`docs/zh/workflow.md`](zh/workflow.md). Any edit to one MUST land
> with a matching edit to the other in the same PR.

## Branch layout — new branch is mandatory

Every change MUST land on a branch cut from latest `main` — never commit or push
directly to `main` (enable the local pre-push guard once per clone via
`git config core.hooksPath .githooks`):

| Prefix | Use for |
|---|---|
| `feature/<name>` | new capability or surface extension |
| `fix/<name>` | defect fix (requires Bug-to-Guard + Class-Wide Sweep) |
| `refactor/<name>` | structural cleanup or documentation refactor without contract changes |
| `chore/<name>` | release cuts, dependency updates, tooling maintenance |

Keep branches short-lived and kebab-case (`feature/eddystone-decoder`,
`fix/menubar-command-export`).

## Per-change spec workflow (OpenSpec 2.x)

Every behaviour-affecting branch carries an OpenSpec change validated against
pinned `@fission-ai/openspec@2.2.0` via `python3 scripts/openspec_check.py`.

### 1. Propose

Use the `openspec-propose` skill or run:

```bash
npx --yes @fission-ai/openspec@2.2.0 new change <kebab-name>
```

Each change directory (`openspec/changes/<kebab-name>/`) carries four artifacts:

| File | Content |
|---|---|
| `proposal.md` | **Why** + **What Changes** + **`## Surfaces`** (explicit impact across `CLI`, `TUI`, `Daemon`, `Menu Bar`, `Relay`, `Mobile` — enforced by `./scripts/check-design.sh`) + **Impact** |
| `design.md` | Key architectural decisions, rejected alternatives, risks |
| `tasks.md` | Implementation checklist (never put "open a PR", "wait for CI", "merge", or "manual real-device QA" as checkboxes) |
| `specs/<capability>/spec.md` | Spec **delta** (`### ADDED Requirement: ...`, `### MODIFIED Requirement: ...`, `### REMOVED Requirement: ...`) |

### 2. Implement & verify

1. Update `tests/TESTING.md` and `docs/zh/TESTING.md` *before* writing new automated test cases.
2. Implement code + tests and verify mutation sanity on new regression guards.
3. If `src/diting/companion/protocol/` or shared BLE/OUI tables changed, run `make sync-mobile` to sync `../diting-mobile` and run Dart conformance tests.
4. Tick completed `tasks.md` items and run `make check` locally.

### 3. Archive (in the same PR)

Once every `tasks.md` checkbox is complete and validated, archive the change
**inside the same PR** before merging (`./scripts/check-design.sh` blocks PRs
that leave a fully-checked change unarchived):

```bash
npx --yes @fission-ai/openspec@2.2.0 archive <kebab-name> --yes
```

Archiving applies the spec deltas into canonical
`openspec/specs/<capability>/spec.md` and moves the change record to
`openspec/changes/archive/<YYYY-MM-DD>-<kebab-name>/`.

### 4. PR, CI, Squash-Merge & Autonomous Release

Use shell-safe file flags (`git commit -F <path>` and `gh pr create --body-file <path>`),
filling out `## Surfaces`, `## Regression Guard & Class-Wide Sweep` (mandatory on
bugfixes), and `## Acceptance`. Once all required CI jobs pass, squash-merge
immediately (`gh pr merge --squash --delete-branch`) and fast-forward local `main`.
When shipping release-ready work or fulfilling a release/install request, execute
version bumps, `vX.Y.Z` release tagging, affected surface deployments (`relay/`
and `ccy.dev`/`ccy.pub` `install.sh` sync), local upgrade verification, and the
Structured Release Test Report end-to-end without pausing for confirmation
(preserving existing access/audience policies).

## Capabilities vs changes

- **Capability** (`openspec/specs/<capability>/spec.md`) — long-lived behaviour
  contract (33 canonical specs indexed in [`openspec/README.md`](../openspec/README.md)).
- **Change** (`openspec/changes/<id>/` → `openspec/changes/archive/...`) — one
  discrete unit of work updating one or more capabilities.

## Test layers & discipline

| Layer | Runner | Location |
|---|---|---|
| Python unit + CLI + TUI smoke (EN & ZH) | `uv run pytest` & `DITING_LANG=zh uv run pytest` | `tests/test_*.py` |
| Relay Worker + Durable Object + D1 | `(cd relay && npm test)` | `relay/test/` |
| Swift Helper + Menu Bar Vision Pixel-OCR & Tail-Pixel-Diff | `(cd helper && swift test)` | `helper/Tests/DitingMenuBarTests/` |
| Synthetic TUI visual snapshot regression | `uv run python scripts/tui_snapshot.py --mode regression --check` | `snapshot-output/` |
| Design, OpenSpec, hygiene, docs parity, protocol manifest & calm-UX gate | `./scripts/check-design.sh` (`scripts/check_calm_ux.py`) | `scripts/` |

Real-environment snapshot exploration (`uv run python scripts/tui_snapshot.py --mode explore`)
is for live Mac audits and is not part of hermetic CI.

### Bug-to-Guard & Class-Wide Sweep (required on every bug fix)

Fixing a single symptom is incomplete. Every defect discovered during iteration,
review, or live testing requires four steps:

1. **Targeted regression test + mutation sanity**: Reproduce the defect in an
   automated test and deliberately break the fix once to confirm the test goes red.
2. **Class-wide pattern sweep**: Extract the root failure pattern (e.g. invalid
   POSIX `exec VAR=val`, naive timezone conversion, missing TCC redaction branch,
   untranslated CLI error) and sweep the entire repo — plus `diting-mobile`
   where shared — fixing every analogous site together.
3. **Parameterized / invariant guard**: Upgrade the regression test to a
   parameterized matrix or source-level invariant so the whole defect class
   cannot recur.
4. **PR & Release Report traceability**: Document the sweep under
   `## Regression Guard & Class-Wide Sweep` in the PR and in the Release Test
   Report ([`docs/RELEASE.md`](RELEASE.md)).

### Pre-push gate (`make check`)

Run `make check` before opening or updating any PR:

```bash
uv run ruff check src tests scripts
uv run pytest
DITING_LANG=zh uv run pytest
(cd relay && npm test)
(cd helper && swift test)
uv run python scripts/tui_snapshot.py --mode regression --check
./scripts/check-design.sh
```

## Developer flow vs end-user install

Two clean installation paths can coexist on the same Mac:

- **Developer checkout** (`git clone` + `uv sync --all-groups` + `make helper` +
  `uv run diting`). Automatically resolves the in-repo `helper/diting.app` first
  in `_helper.find_helper()`.
- **End-user distribution** (`curl -fsSL https://ccy.dev/diting/install | bash`,
  mainland mirror `https://ccy.pub/diting/install`, or
  `brew install --cask chenchaoyi/tap/diting`). Installs a notarized Developer ID
  frozen binary and universal2 `diting.app` into `~/.local/share/diting/` +
  `~/Library/Application Support/diting/diting.app` (or `/Applications/diting.app`
  under Homebrew Cask). Release steps live in [`docs/RELEASE.md`](RELEASE.md).

## CHANGELOG & bilingual parity

- **Release-time CHANGELOG**: Do not add `[Unreleased]` entries on feature/fix
  PRs; OpenSpec archives record per-PR history. `CHANGELOG.md` and
  `docs/zh/CHANGELOG.md` are compiled together when cutting `vX.Y.Z`.
- **EN ↔ ZH parity**: Every `src/diting/i18n.py` edit updates EN and `_ZH`
  together; every `README.md`, `DEVELOPMENT.md`, `tests/TESTING.md`,
  `helper/README.md` (`docs/zh/HELPER.md`), `docs/<file>.md`, and
  `docs/explainers/<file>.md` edit lands with its `docs/zh/` counterpart in the
  same PR (verified mechanically by `./scripts/check-design.sh`).

## When OpenSpec is not required

- Documentation-only, README, or CHANGELOG updates (`refactor/` or `chore/`
  branch, `make check` still required).
- Emergency CI build fixes that do not alter product contracts.
