# diting (谛听) — canonical agent & contributor guide

A real-time macOS listening post for Wi-Fi, BLE, Bonjour, LAN inventory, link
health, RF environment monitoring, room privacy & gateway security audits, and
encrypted companion sync with `diting-mobile`. Pure Python TUI/CLI/Daemon on
top of a unified native Swift Menu Bar & TCC bundle (`diting.app`, with legacy
`diting-tianer.app` fallback), plus a blind Cloudflare Worker + Durable Object
+ D1 relay (`relay/`).

> **Single source of truth.** `CLAUDE.md` and `GEMINI.md` are thin `@AGENTS.md`
> pointers. Add repo rules here, never in those pointers.

## Quick orientation

```
src/diting/          ← Python TUI + CLI + analyzers + decoders + companion
helper/Sources/      ← Swift helper bundle (CoreWLAN + CoreBluetooth + AVFoundation)
relay/               ← Blind Cloudflare Worker + D1 + APNs relay
openspec/            ← Spec-driven development (OpenSpec 2.x, config.yaml)
docs/                ← Workflow, troubleshooting, screenshots, translations,
                       design system (`docs/design/diting-design/`)
scripts/             ← Engineering tooling (check-design, openspec_check, snapshot, release)
tests/               ← pytest unit + Textual smoke tests
```

## Deploy & artifact boundaries

Do not assume merging code to `main` deploys every surface:

| Artifact | Source | How it ships |
|---|---|---|
| **Desktop CLI + Menu Bar Bundle + Homebrew Cask** | `src/diting/`, `helper/`, `scripts/render_homebrew_cask.py` | Git tag `vX.Y.Z` → `.github/workflows/release.yml` (Developer ID signed + Apple-notarized arm64 & x86_64 tarballs + universal2 `diting.app` + `SHASUMS256.txt` + auto-push to `chenchaoyi/homebrew-tap`); sync `ccy.dev`/`ccy.pub` only when `install.sh` changes |
| **Companion Relay** | `relay/` | Manual deploy to `https://diting-relay.ccy.dev`: `cd relay && npm run migrate:remote && npm run deploy` (code changes on `main` do **not** auto-deploy) |
| **Companion Wire Contract** | `src/diting/companion/protocol/` | Regenerate here (`python -m diting.companion.protocol._generate`), then re-vendor into sibling repo `../diting-mobile/protocol/` |
| **Mobile App** | sibling repo `../diting-mobile` | Independent Flutter release cadence; never merge into a monorepo |

## Workflow — OpenSpec 2.x (read before non-trivial changes)

This repo runs on **OpenSpec-style SDD** (pinned `@fission-ai/openspec@2.2.0`).
Behaviour-affecting changes carry a proposal under `openspec/changes/<id>/`
and are archived **in the same PR** once implementation is complete.

- Architecture & 6-surface blueprint: `docs/architecture.md` (中文：`docs/zh/architecture.md`)
- OpenSpec config & rules: `openspec/config.yaml` and `openspec/AGENTS.md`
- Capability index: `openspec/README.md`
- Contributor guide: `DEVELOPMENT.md` (中文：`docs/zh/DEVELOPMENT.md`)
- SDD detail: `docs/workflow.md` (中文：`docs/zh/workflow.md`)
- Release & test report guide: `docs/RELEASE.md` (中文：`docs/zh/RELEASE.md`)
- Canonical test plan: `tests/TESTING.md` (中文：`docs/zh/TESTING.md`)
- Security & secrets: `SECURITY.md`
- Common pitfalls: `docs/TROUBLESHOOTING.md`

### Hard rules (review-blocking)

1. **New branch only.** Cut from latest `main` with `feature/`, `fix/`,
   `refactor/`, or `chore/` prefix. Never commit or push directly to `main`
   (enable local guard once per clone: `git config core.hooksPath .githooks`).
2. **OpenSpec change + `## Surfaces` + same-PR archive.** Behaviour-affecting
   work starts with `openspec/changes/<id>/` (`openspec-propose`), includes a
   `## Surfaces` section covering all six surfaces (`CLI`, `TUI`, `Daemon`,
   `Menu Bar`, `Relay`, `Mobile`), validates via
   `python3 scripts/openspec_check.py --changes` and `./scripts/check-design.sh`,
   and archives **in the same PR** (`openspec archive <id> --yes`) before merge.
   Never put "open a PR", "wait for CI", "merge", or "real-device manual QA" as
   `tasks.md` checkboxes; record manual/device acceptance limits under PR
   `## Acceptance`.
3. **Run full local gate before push (`make check`).** Covers:
   ```bash
   uv run ruff check src tests scripts
   uv run pytest
   DITING_LANG=zh uv run pytest
   (cd relay && npm test)
   (cd helper && swift test)
   uv run python scripts/tui_snapshot.py --mode regression --check
   ./scripts/check-design.sh
   ```
   When touching `src/diting/companion/protocol/` or shared BLE/OUI data tables,
   also run `make sync-mobile` (or `make sync-mobile-check`).
4. **Test-first, mutation sanity & class-wide regression guards.**
   - Update `tests/TESTING.md` and `docs/zh/TESTING.md` before writing tests.
   - Before shipping a new guard or regression test, deliberately break the
     guarded behaviour once (or verify why it would fail) to ensure the test
     actually goes red on regressions.
   - **Bug-to-Guard + Class-Wide Sweep (`举一反三同类防控`)**: Whenever fixing
     an existing defect discovered in iteration or live testing, you MUST:
     (a) add a targeted regression test that reproduces the defect and passes
     mutation sanity, (b) extract the underlying failure pattern and sweep the
     codebase (and sibling surfaces) for analogous sites, fixing any matching
     gaps, and (c) add a parameterized or invariant-level guard test so the
     whole defect class cannot regress. Document this in the PR under
     `## Regression Guard & Class-Wide Sweep`.
5. **Structured Release Test Report.** Every release (Desktop `vX.Y.Z`, Relay
   deploy, or cross-repo cut) MUST deliver a structured Release Test Report
   following `docs/RELEASE.md` (中文：`docs/zh/RELEASE.md`), covering:
   (a) Executive Verdict (`GO / NO-GO`, artifacts, scope, untested boundaries),
   (b) Changes & Risk Matrix, (c) Test Cases & Class-Wide Regression Guards
   (mapping discovered bugs to added guards & sweeps), and (d) Reproducible
   Execution Evidence (commands, exit codes, counts, CI runs, live smoke checks).
6. **EN ↔ ZH parity.** Every `i18n.py` EN-key edit MUST update the ZH catalog
   (no duplicate keys, no untranslated UI strings). Every `docs/<file>.md`
   edit MUST land with a matching `docs/zh/<file>.md` edit in the same PR
   (except explicitly single-language engineering logs like
   `docs/TROUBLESHOOTING.md` and `docs/design/`).
7. **README stays current.** User-facing surface changes update both
   `README.md` and `docs/zh/README.md` in the same PR.
8. **Shell-safe PRs & commits.** Never use `gh pr create --body "$(cat <<'EOF'...)"`
   with double quotes (backticks execute in subshells). Use `--body-file <path>`
   and `git commit -F <path>` for multi-line markdown.
9. **Autonomous merge, release & surface deployment on green CI.** Once a PR
   opened for an authorized task passes all required CI checks, squash-merge it
   immediately (`gh pr merge --squash --delete-branch`) and fast-forward local
   `main`. When shipping release-ready work or when a release/install is
   requested, execute the full delivery pipeline end-to-end **without pausing
   for maintainer confirmation**: cut the release PR and `vX.Y.Z` tag (notarized
   GitHub Release + `chenchaoyi/homebrew-tap`), deploy `relay/`
   (`npm run migrate:remote && npm run deploy`) when `relay/src/` or
   `relay/migrations/` changed, sync provenance-pinned `install.sh` to
   `ccy.dev`/`ccy.pub` when `install.sh` changed, upgrade/verify the local
   installation, and publish the Structured Release Test Report — always
   preserving existing access and audience policies. Pause only for genuinely
   unresolved product or architecture decisions.

Do not hand-edit `openspec/specs/*` outside of an OpenSpec archive step
(except filling placeholder `## Purpose` headers or fixing validation errors).

## Run / test commands

```bash
uv run diting                                                  # launch TUI
make check                                                     # full local CI gate
uv run pytest                                                  # unit + smoke
uv run python scripts/tui_snapshot.py --mode regression --check
uv run python scripts/tui_snapshot.py --mode explore           # real-env audit
python3 scripts/openspec_check.py --specs                      # pinned OpenSpec 2.2.0
```

## Privacy & security

See `SECURITY.md` for secret locations, rotation order (rotate first, scrub
history second), and privacy rules:

- BLE / Wi-Fi captures contain real BSSIDs / SSIDs / device names / IPs. They
  live in `/tmp/` by default and never get committed.
- `aps.yaml`, `scenes.yaml`, `diting-*.jsonl`, `diting-familiarity.json`, and
  `diting-companion.json` (holds the secretbox key) are git-ignored.
- Never commit work/corporate emails in git author/committer metadata.

## Companion protocol (cross-repo, canonical here)

The desktop↔mobile pairing wire contract — `companion-protocol` — is **owned by
this repo** under `src/diting/companion/protocol/` (versioned; JSON Schema +
golden fixtures + `manifest.json` hashes). `diting-mobile` vendors these
artifacts under its own `protocol/` and verifies them via
`test/protocol/conformance_test.dart`; it must not redefine the format. Any
protocol-affecting change is paired across both repos at the same version,
regenerated here first (`python -m diting.companion.protocol._generate`), then
re-vendored.

## Project-specific conventions

- Python target: 3.11+. Type hints throughout. `from __future__ import annotations`
  in every module.
- User-visible strings go through `t()` in `src/diting/i18n.py`. EN is the
  catalog key; ZH is the alternate catalog.
- Column-aligned widgets use `pad_cells` / `fit_cells`, NOT `str.ljust` — CJK
  glyphs occupy two terminal cells.
- Helper schema integers bump additively; Python tolerates older schemas and
  never breaks back-compat.
- Decoders live under `src/diting/decoders/`, register via `@register`, and
  **must not raise** on malformed input — abstain (`return None`) instead.

## Design

This repo has a design system at `docs/design/diting-design/`. Whenever
generating UI, marketing copy, README sections, snapshot mocks, or visual
artifacts for diting:

- Read `docs/design/diting-design/README.md` first.
- Use `docs/design/diting-design/colors_and_type.css` for any HTML.
- Copy assets out of `docs/design/diting-design/assets/` rather than drawing
  new SVGs or generating images.
- Follow the voice & calm-hierarchy rules: lowercase `diting`, you-not-we, no
  emoji, parenthesised italic empty states, **monochrome-first consumer UI**
  ("idle is quiet monochrome; only Needs-You wears semantic color; zero rainbow
  pill soup or ALL-CAPS badge chrome; every alert states Verdict → Why → Next
  step" — mechanically gated by `scripts/check_calm_ux.py` inside
  `./scripts/check-design.sh`).
- The pixel-art beast in `assets/logo-mark.svg` is the only mark. Do not
  redesign it.
