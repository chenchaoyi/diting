# diting (谛听) — canonical agent & contributor guide

A real-time macOS terminal listening post for Wi-Fi, BLE, Bonjour, LAN
inventory, link health, RF environment monitoring, and encrypted companion
sync with `diting-mobile`. Pure Python TUI/CLI on top of a small Swift helper
bundle (`diting-tianer.app`) that owns macOS TCC permissions, plus a blind
Cloudflare Worker + D1 relay (`relay/`).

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
| **Desktop CLI + Helper tarball** | `src/diting/`, `helper/` | Git tag `vX.Y.Z` → `.github/workflows/release.yml` (arm64 + x86_64 tarballs + universal2 helper + `SHASUMS256.txt`) |
| **Companion Relay** | `relay/` | Manual deploy: `cd relay && npm run migrate:remote && npm run deploy` (code changes on `main` do **not** auto-deploy) |
| **Companion Wire Contract** | `src/diting/companion/protocol/` | Regenerate here (`python -m diting.companion.protocol._generate`), then re-vendor into sibling repo `../diting-mobile/protocol/` |
| **Mobile App** | sibling repo `../diting-mobile` | Independent Flutter release cadence; never merge into a monorepo |

## Workflow — OpenSpec 2.x (read before non-trivial changes)

This repo runs on **OpenSpec-style SDD** (pinned `@fission-ai/openspec@2.2.0`).
Behaviour-affecting changes carry a proposal under `openspec/changes/<id>/`
and are archived **in the same PR** once implementation is complete.

- OpenSpec config & rules: `openspec/config.yaml` and `openspec/AGENTS.md`
- Capability index: `openspec/README.md`
- Contributor guide: `DEVELOPMENT.md` (中文：`docs/zh/DEVELOPMENT.md`)
- SDD detail: `docs/workflow.md` (中文：`docs/zh/workflow.md`)
- Canonical test plan: `tests/TESTING.md` (中文：`docs/zh/TESTING.md`)
- Security & secrets: `SECURITY.md`
- Common pitfalls: `docs/TROUBLESHOOTING.md`

### Hard rules (review-blocking)

1. **New branch only.** Cut from latest `main` with `feature/`, `fix/`,
   `refactor/`, or `chore/` prefix. Never commit or push directly to `main`
   (enable local guard once per clone: `git config core.hooksPath .githooks`).
2. **OpenSpec change + same-PR archive.** Behaviour-affecting work starts with
   `openspec/changes/<id>/` (`openspec-propose`), validates via
   `python3 scripts/openspec_check.py --changes`, and archives **in the same
   PR** (`openspec archive <id> --yes`) before merge. Never put "open a PR",
   "wait for CI", "merge", or "real-device manual QA" as `tasks.md` checkboxes;
   record manual/device acceptance limits under PR `## Acceptance`.
3. **Run full local gate before push (`make check`).** Covers:
   ```bash
   uv run ruff check src tests scripts
   uv run pytest
   DITING_LANG=zh uv run pytest
   (cd relay && npm test)
   uv run python scripts/tui_snapshot.py --mode regression --check
   ./scripts/check-design.sh
   ```
4. **Test-first & mutation sanity.** Update `tests/TESTING.md` and
   `docs/zh/TESTING.md` before writing tests. Before shipping a new guard or
   regression test, deliberately break the guarded behaviour once (or verify
   why it would fail) to ensure the test actually goes red on regressions.
5. **EN ↔ ZH parity.** Every `i18n.py` EN-key edit MUST update the ZH catalog
   (no duplicate keys, no untranslated UI strings). Every `docs/<file>.md`
   edit MUST land with a matching `docs/zh/<file>.md` edit in the same PR
   (except explicitly single-language engineering logs like
   `docs/TROUBLESHOOTING.md` and `docs/design/`).
6. **README stays current.** User-facing surface changes update both
   `README.md` and `docs/zh/README.md` in the same PR.
7. **Shell-safe PRs & commits.** Never use `gh pr create --body "$(cat <<'EOF'...)"`
   with double quotes (backticks execute in subshells). Use `--body-file <path>`
   and `git commit -F <path>` for multi-line markdown.
8. **Auto-merge on green CI.** Once a PR opened for an authorized task passes all
   required CI checks, squash-merge it immediately (`gh pr merge --squash
   --delete-branch`) and fast-forward local `main` — do not pause to ask for
   merge confirmation on routine PRs. Still pause for maintainer confirmation
   before cutting release tags, deploying `relay/` to production, or making
   unresolved product/architecture decisions.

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
- Follow the voice rules: lowercase `diting`, you-not-we, no emoji,
  parenthesised italic empty states.
- The pixel-art beast in `assets/logo-mark.svg` is the only mark. Do not
  redesign it.
