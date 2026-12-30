# headless-capture Specification Delta

## ADDED Requirements

### Requirement: Background daemon SHALL keep scene resolution dynamic, prevent split-brain writes, and deduplicate steady-state telemetry
`diting daemon install` and `diting daemon start` SHALL omit `--scene` from `ProgramArguments` unless explicitly specified on the CLI so `diting daemon run` resolves scenes dynamically (including `gateway_mac` and `WPA2 Enterprise` heuristics when `ssid` is TCC-redacted); `install_launch_agent` SHALL stop any unmanaged daemon before `launchctl bootstrap` while `run_daemon_async` holds a non-blocking `fcntl.flock` on `daemon.lock`; `desktop_status` heartbeats SHALL emit immediately on meaningful state changes (including `online: false` on graceful stop) and every 300s in steady state; `FamiliarityStore.flush()` SHALL merge concurrent on-disk peer mutations under an advisory lock; and `summarize_outages()` SHALL compute total downtime over the union of overlapping outage intervals.

#### Scenario: Unspecified daemon install preserves dynamic scene detection and union downtime
- **WHEN** `diting daemon install` runs without `--scene` on a TCC-redacted `WPA2 Enterprise` network and overlapping `router` + `wan` outages occur
- **THEN** `dev.ccy.diting.daemon.plist` omits `--scene`, `diting daemon run` auto-detects `office`, and `summarize_outages()` counts overlapping downtime intervals once
