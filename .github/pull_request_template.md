<!--
Thanks for the PR. The checklist below mirrors AGENTS.md and docs/workflow.md.
Tick what applies; strike through (~~text~~) what doesn't.
-->

## Summary

<!-- 1–3 sentences: what changed and why. -->

## Surfaces

<!-- Note impact on each surface: Desktop (Python/Helper), Relay (CF Worker), Mobile (diting-mobile). -->

- Desktop (Python / Swift Helper):
- Relay (`relay/`):
- Mobile (`diting-mobile`):

## Branch + OpenSpec

- [ ] Branched from latest `main` (`feature/*`, `fix/*`, `refactor/*`, or `chore/*`)
- [ ] OpenSpec change created for behaviour-affecting work, validated with `python3 scripts/openspec_check.py --changes`, and **archived in this same PR** (`openspec archive <id> --yes`) — OR `chore/`-only touching no behaviour
- [ ] `python3 scripts/openspec_check.py --specs` passes locally

## Tests & Gates

- [ ] Unit tests added / updated for new behaviour
- [ ] Deliberate regression / mutation check verified (new test fails when the guarded behaviour is broken)
- [ ] `tests/TESTING.md` and `docs/zh/TESTING.md` updated where the test surface shifted
- [ ] Local `make check` is green (`ruff`, `pytest` EN+ZH, `relay` vitest, `tui_snapshot --check`, `scripts/check-design.sh`)

## Docs & Parity

- [ ] `README.md` and `docs/zh/README.md` updated if user-facing surfaces changed
- [ ] EN ↔ ZH parity preserved (`i18n.py` + `docs/*.md` ↔ `docs/zh/*.md`)

## Acceptance

<!-- Record any manual, real-device, TCC, or Cloudflare deploy verification steps here (never as tasks.md checkboxes). -->
