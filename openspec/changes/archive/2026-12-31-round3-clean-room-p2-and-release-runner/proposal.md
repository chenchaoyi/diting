# Proposal: Round 3 Clean-Room P2 Convergence & macOS 15 Release Runner

## Why

Independent Round 3 clean-room verification and the `v3.2.0` tag run uncovered two P2 desktop parity gaps and a retired GitHub Actions runner image:
1. Standalone TUI companion sync (`DitingApp._maybe_offer_tui_desktop_status`) read non-existent `median_ms` instead of `rtt_ms` on `LatencyAggregate`, causing `gateway_rtt_ms` and `wan_rtt_ms` to be `None` when TUI ran without `diting daemon`.
2. `MenuBarPopoverView.swift`'s `localizeCheckupTitle` missed three BLE tracker labels emitted by `camera_checkup.py` (`Apple AirTag / Find My`, `Apple Find My tracker`, `Google Find My tracker`).
3. GitHub Actions retired `macos-14` (`macos-14-arm64-us-default`) on 2026-12-30, cancelling `.github/workflows/release.yml`'s `build` job at start.

## What Changes

- Fix `DitingApp._maybe_offer_tui_desktop_status` (`src/diting/tui/app.py`) to read `rtt_ms` on `LatencyAggregate`, with an AST class-wide guard preventing `median_ms` attribute drift across `src/diting/`.
- Normalize `localizeCheckupTitle` (`helper/Sources/diting-tianer/MenuBarPopoverView.swift`) case-insensitively across every BLE tracker title emitted by `camera_checkup.py` and `ble.py`.
- Migrate `.github/workflows/release.yml` (and `docs/RELEASE.md` / `docs/zh/RELEASE.md`) from retired `macos-14` to `macos-15` (`timeout-minutes: 60`), guarded by a workflow runner-image test.

## Surfaces

- **CLI**: No CLI flag or JSON schema change.
- **TUI**: Standalone TUI (`_daemon_active == False`) now forwards live `gateway_rtt_ms` and `wan_rtt_ms` in `desktop_status` payloads.
- **Daemon**: Unchanged (`CaptureEngine` already reads `rtt_ms`).
- **Menu Bar**: `localizeCheckupTitle` translates all canonical BLE tracker labels in Chinese inline Checkup and copied Markdown reports; `release.yml` builds notarized universal2 `diting.app` on `macos-15`.
- **Relay**: Unchanged.
- **Mobile**: Receives populated `gateway_rtt_ms` / `wan_rtt_ms` from standalone TUI sessions; sibling mobile PR adds matching BLE tracker title localization.
