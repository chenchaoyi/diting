## ADDED Requirements

### Requirement: Full-package ZH catalog coverage SHALL be enforced by an AST audit guard
Every literal `t("...")` key across all Python modules under `src/diting/` (including `tui.py`, `cli.py`, `analyze.py`, and companion modules) SHALL have a corresponding entry in `i18n._ZH` (except explicitly allowlisted language-neutral unit/symbol tokens), enforced by an automated AST test in `tests/test_i18n.py`.

#### Scenario: Every src/diting t() call resolves in the ZH catalog
- **WHEN** the full-package AST audit scans all `src/diting/**/*.py` files
- **THEN** zero literal `t()` keys are missing from `i18n._ZH`
