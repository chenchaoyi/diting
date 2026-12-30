# headless-capture Specification Delta

## ADDED Requirements

### Requirement: diting daemon SHALL manage a user-level launchd background sentinel with lockfile coexistence
`diting daemon` SHALL manage a user-level macOS `launchd` LaunchAgent
(`dev.ccy.diting.daemon`) supporting `install`, `uninstall`, `start`, `stop`,
`restart`, `status`, `logs`, and `run` (with `--json`). While running, the
daemon SHALL hold a PID-and-start-time-verified `~/.diting/daemon.lock`, write
atomic `0600` status snapshots to `~/.diting/daemon-status.json`, and service
companion v4 telemetry and commands. When `DitingApp` (TUI) starts while an
external `diting daemon` holds `daemon.lock`, the TUI SHALL suppress its own
duplicate companion sink/command polling and surface `daemon: active` in its
subtitle.

#### Scenario: TUI detects active daemon and suppresses duplicate companion sink
- **WHEN** `daemon.lock` references a live external PID with matching `pid_start_time` and `DitingApp` initializes
- **THEN** `is_daemon_running()` returns true, `DitingApp` leaves `_companion_sink` disabled to avoid sequence conflicts, and the subtitle includes `daemon: active`

#### Scenario: Stale daemon lock from dead or reused PID is ignored
- **WHEN** `daemon.lock` references a non-existent PID or mismatched `pid_start_time`
- **THEN** `is_daemon_running()` returns false and `diting daemon status --json` reports `running: false`
