# Proposal: `diting daemon` Background Service & Unified `diting.app` Menu Bar (Stage 3A)

## Why

Until now, `diting` on macOS only ran while a terminal TUI or manual `diting stream` / `capture` process was kept open, and the TCC helper lived as a single-purpose permission stub named `diting-tianer.app`. Stage 3A completes the desktop evolution defined in `docs/architecture.md`:

1. **`diting daemon`**: A user-level macOS `launchd` background sentinel (`~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`) that runs continuous sensing, E2EE companion sync/push, v4 remote command handling, and atomic status publication (`~/.diting/daemon-status.json`), coexisting cleanly with the interactive TUI (`daemon.lock` auto-mutes duplicate TUI companion egress).
2. **Unified `diting.app` Menu Bar (retiring `diting-tianer`)**: Merges a lightweight native AppKit Menu Bar controller directly into the Swift helper bundle, renaming it to **`diting.app`** (`dev.ccy.diting.desktop`, executable `diting-app`) while retaining seamless fallback to legacy `diting-tianer.app` paths during migration.

## What Changes

- Add `src/diting/daemon.py` and `src/diting/cli/daemon_cmd.py` (`diting daemon {install|uninstall|start|stop|restart|status|logs|run} [--json]`).
- Wire `CaptureEngine` to publish `daemon-status.json`, `desktop_status` v4 telemetry, `lan_snapshot`, `OutageTracker`, and v4 remote control commands (`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, `lan.port_scan`).
- Update `DitingApp` (TUI) to detect an active external `diting daemon`, suppress duplicate `CompanionSink` / command polling, and display `daemon: active` in the header subtitle.
- Upgrade `helper/` (`Package.swift`, `Info.plist`, `build.sh`, `MenuBarController.swift`, `main.swift`, `AppDelegate.swift`, `InfoPlist.strings`) to build `diting.app` (`diting-app`) with a native macOS Menu Bar UI + `--setup` onboarding trigger + optional `DITING_CODESIGN_IDENTITY`.
- Update `_helper.py`, `permission.py`, `install.sh`, `scripts/package_release.sh`, `.github/workflows/release.yml`, `Makefile`, and EN/ZH docs with `diting.app` priority + legacy `diting-tianer.app` fallback.

## Surfaces

- **CLI (`wifiscope`)**: Adds `diting daemon` subcommand (`install`, `uninstall`, `start`, `stop`, `restart`, `status`, `logs`, `run`, all supporting `--json`).
- **TUI (`wifiscope`)**: Detects `is_daemon_running()` via `~/.diting/daemon.lock`, mutes duplicate companion egress when daemon owns the channel, and surfaces `daemon: active` in the subtitle.
- **Daemon (`diting daemon`)**: New surface — user-level `launchd` service (`dev.ccy.diting.daemon`), PID-verified lockfile, atomic `0600` `daemon-status.json`, continuous sensing + v4 companion control plane.
- **Menu Bar (`diting.app`)**: New unified surface retiring `diting-tianer.app` — lightweight native AppKit `NSStatusItem` reading `daemon-status.json` on demand and dispatching daemon / camera / TUI / checkup / TCC setup actions, while preserving all short-lived headless CLI subcommands (`scan`, `ble-scan`, `camstream`, …).
- **Relay (`wifiscope/relay/`)**: Not modified in Stage 3A (already upgraded to v4 and deployed in Stage 2).
- **Mobile (`diting-mobile`)**: Consumes `desktop_status.daemon_active` landed in v4; mobile local depth features (`follows_you`, Speed/Bufferbloat, SweetSpot) land in paired Stage 3B PR.

## Impact

- Retires `diting-tianer` user-facing naming in favor of `diting.app` (`diting` / `谛听`), with backward-compatible discovery fallback in `_helper.find_helper()` and `install.sh`.
- Zero root privileges required; user-level `launchd` plist lives under `~/Library/LaunchAgents/`.
