## ADDED Requirements

### Requirement: File-mode JSONL event logs SHALL be created with owner-only `0600` permissions
`EventLogger.to_path()` SHALL open capture files with mode `0600` so BSSIDs, SSIDs, device names, and LAN addresses logged to disk are never world-readable.

#### Scenario: New JSONL capture log has 0600 permissions
- **WHEN** `EventLogger.to_path(path)` creates a new JSONL log file
- **THEN** the file's permission bits are `0600`
