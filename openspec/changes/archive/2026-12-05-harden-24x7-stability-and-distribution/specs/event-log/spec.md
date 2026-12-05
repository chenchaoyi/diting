## ADDED Requirements

### Requirement: EventLogger SHALL support bounded size-based log rotation with `0600` permissions and capture ingestion SHALL strip ANSI control characters
File-backed `EventLogger.to_path()` SHALL support size-based rotation (configurable via `max_bytes` / `DITING_LOG_MAX_MB`, retaining bounded numbered backups created with mode `0600`). Untrusted wireless/LAN identifiers (SSIDs, BLE names, Bonjour names/hosts, LAN hostnames/NBNS/UPnP names) SHALL have ANSI escape sequences and ASCII control characters stripped before rendering or logging.

#### Scenario: Oversized JSONL file rotates while keeping 0600 permissions
- **WHEN** writes to a file-backed `EventLogger` exceed `max_bytes`
- **THEN** the current file rotates to `.1` and a fresh `0600` log file continues receiving events

#### Scenario: ANSI escape sequences are stripped from untrusted names
- **WHEN** a remote SSID or BLE device advertises an ANSI CSI/OSC escape sequence
- **THEN** `sanitize_text` removes the escape sequence and control characters while preserving printable UTF-8/CJK text
