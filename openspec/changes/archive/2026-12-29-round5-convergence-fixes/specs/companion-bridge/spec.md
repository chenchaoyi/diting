## ADDED Requirements

### Requirement: `companion status` and `companion camera` SHALL fail cleanly on corrupt state files
When `diting-companion.json` is malformed or unreadable, `diting companion status` and `diting companion camera` SHALL emit a clear error message (or structured JSON error under `--json`) pointing the user to `diting companion pair` or `unpair` and exit with code 1 instead of raising an unhandled exception.

#### Scenario: Corrupt companion state in status/camera exits 1 cleanly
- **WHEN** `diting-companion.json` contains invalid JSON and the user runs `diting companion status --json` or `diting companion camera status --json`
- **THEN** the command emits a structured JSON error on stderr and exits with code 1
