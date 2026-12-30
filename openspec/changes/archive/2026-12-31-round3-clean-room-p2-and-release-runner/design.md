# Design: Round 3 Clean-Room P2 Convergence & macOS 15 Release Runner

## Decisions

1. **Canonical `LatencyAggregate.rtt_ms` attribute**: `LatencyAggregate` is a frozen `slots=True` dataclass exposing `rtt_ms` (`capture.py:846-847`). Using `getattr(gw_agg, "rtt_ms", None)` in `DitingApp._maybe_offer_tui_desktop_status` aligns standalone TUI telemetry with `CaptureEngine`, and a repo-wide AST attribute check prevents future `.median_ms` / `getattr(..., "median_ms")` regressions.
2. **Case-insensitive BLE tracker title table in Swift**: Lowercasing trimmed titles in `localizeCheckupTitle` handles both desktop (`Google Find My tracker`, `Apple Find My tracker`, `Apple AirTag / Find My`) and title-cased variants (`Tile Tracker`, `Chipolo Tracker`) in one table.
3. **Supported Apple Silicon release runner (`macos-15`)**: `macos-15` provides native `arm64` + Rosetta 2 `x86_64` packaging for the single-job universal2 notarized `diting.app` release pipeline, with `timeout-minutes: 60` and a static CI workflow guard rejecting retired runner labels (`macos-11`..`macos-14`, `ubuntu-18.04`, `ubuntu-20.04`).
