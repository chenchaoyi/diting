## ADDED Requirements

### Requirement: Mutating `companion camera` actions SHALL exit non-zero when unpaired and classify non-TCC failures honestly
`diting companion camera on` and `diting companion camera off` SHALL exit with code 1 (structured JSON error under `--json`) when no companion is paired, while `diting companion camera status` continues to exit 0. When `enable_camera()` fails with `status == "not_paired"` or `status == "error"`, the CLI SHALL emit a message matching that cause instead of reporting a System Settings → Camera permission denial.

#### Scenario: Unpaired camera on/off exits 1
- **WHEN** the user runs `diting companion camera on` or `diting companion camera off` while unpaired
- **THEN** the command emits an error and exits with code 1

#### Scenario: Generic camera error does not blame TCC denial
- **WHEN** `enable_camera()` returns `(False, "error", None)`
- **THEN** the error message reports a camera test capture failure rather than claiming System Settings permission denial
