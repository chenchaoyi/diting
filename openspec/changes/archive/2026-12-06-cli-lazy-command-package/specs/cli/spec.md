## ADDED Requirements

### Requirement: Non-sensor CLI commands SHALL NOT eagerly import `MacOSWiFiBackend` or run scene auto-detection
Importing `diting.cli` and invoking non-sensor commands (`--help`, `--version`, `capabilities`, `analyze`, `companion`, `capture`, `setup`, `update`) SHALL NOT eagerly import `diting.macos_backend` or trigger synchronous CoreWLAN/ARP scene auto-detection at startup; scene detection SHALL run only when launching the TUI or `stream` (including its `watch` / `monitor` aliases).

#### Scenario: Offline commands avoid CoreWLAN import and scene probes
- **WHEN** the user runs `diting --help`, `diting capabilities --json`, or `diting analyze <log.jsonl>`
- **THEN** `diting.macos_backend` is not imported and `_resolve_scene_at_startup` is not called
