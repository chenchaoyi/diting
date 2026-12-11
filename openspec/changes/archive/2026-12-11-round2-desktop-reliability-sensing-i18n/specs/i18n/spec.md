## ADDED Requirements

### Requirement: Locale-independent troubleshoot JSON and complete ZH catalog
`diting troubleshoot --json` SHALL emit canonical English recommendation strings regardless of `DITING_LANG`, translating them only during human-readable output, and `diting capture start --json` SHALL emit structured JSON errors on invalid `--sensors` tokens.

#### Scenario: Troubleshoot under Chinese locale
- **WHEN** `diagnose_from_connection` runs with `DITING_LANG=zh`
- **THEN** the returned dictionary keeps English recommendations while `_render_human` renders localized Chinese text.
