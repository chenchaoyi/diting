## ADDED Requirements

### Requirement: CLI SHALL provide `replay` for chronological JSONL event playback
The CLI SHALL register `replay` as a canonical verb accepting `[PATH]`, `--speed`, `--type`, `--limit`, `--no-delay`, and `--json`. It SHALL sort events by parsed UTC epoch, filter by optional `--type` list, support instant/JSONL or paced terminal playback, and never import `diting.macos_backend` or trigger scene auto-detection.

#### Scenario: Filtered chronological replay
- **WHEN** the user runs `diting replay capture.jsonl --type roam,loss_burst --no-delay`
- **THEN** only `roam` and `loss_burst` events are printed in chronological order and the process exits 0

#### Scenario: Machine-readable JSONL replay
- **WHEN** the user runs `diting replay capture.jsonl --limit 5 --json`
- **THEN** stdout contains up to 5 valid JSONL lines in chronological order with no human chrome

### Requirement: CLI SHALL provide `troubleshoot` for scenario-guided Wi-Fi diagnostics
The CLI SHALL register `troubleshoot` as a canonical verb accepting a scenario (`zoom`, `slow`, or `roam`), optional `--log PATH` for offline diagnosis, and `--json` for structured output (`scenario`, `source`, `verdict`, `checks`, `recommendations`). Unknown scenarios SHALL exit 2.

#### Scenario: Offline Zoom troubleshooting on a lossy log
- **WHEN** the user runs `diting troubleshoot zoom --log bad-call.jsonl --json`
- **THEN** stdout is a JSON object with `"scenario": "zoom"`, `"source": "log"`, `"verdict": "critical"` or `"warn"`, concrete check items, and prioritized recommendations

#### Scenario: Unknown troubleshoot scenario
- **WHEN** the user runs `diting troubleshoot bogus`
- **THEN** stderr names the invalid scenario and the process exits 2
