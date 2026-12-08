## ADDED Requirements

### Requirement: Companion status JSON, readable replay summaries, and ZH troubleshoot/analyze parity
`diting companion status --json` SHALL output a machine-readable pairing summary without secret keys, `diting replay` SHALL format `link_sample` and `scan_summary` as concise human-readable lines, and ZH human output for `troubleshoot` and `analyze` SHALL localize check names, check summaries, source mode, and permission status while keeping JSON output stable English.

#### Scenario: Machine-readable companion status
- **WHEN** a user runs `diting companion status --json`
- **THEN** stdout emits valid JSON containing `"paired"` and pairing metadata without `"secretbox_key"`
