# Tasks: live-selftest-v2-2-3

- [x] Add `ssid`, `bssid`, and `channel` to `diting-tianer scan` interface metadata and add `diting-tianer connection` subcommand (`helper/Sources/diting-tianer/WiFiScan.swift`, `main.swift`); verify `swift build` succeeds.
- [x] Wire helper connection identity into `src/diting/_helper.py` and `src/diting/macos_backend.py`, and update `_denied_hint()` in `src/diting/cli/registry.py` + `src/diting/i18n.py`.
- [x] Fix `ConnectionPanel` label padding (`IP / Router`) and conditional Tx/Max divergence footnote in `src/diting/tui/app.py`.
- [x] Fix BLE event chronological ordering, non-backwards run-length timestamps, and launch-window bonded peripheral `at_launch` tagging in `src/diting/ble.py` and `src/diting/tui/app.py`.
- [x] Improve `diting scan` human output (`src/diting/cli/sensors_cmd.py`), positional session names in `diting capture` (`src/diting/cli/capture_cmd.py`), and `diting checkup` co-located multi-SSID hidden VAP filter + ZH human localization (`src/diting/camera_checkup.py`, `src/diting/cli/checkup_cmd.py`, `src/diting/i18n.py`).
- [x] Decode single-battery Apple Proximity models (`src/diting/decoders/apple_continuity.py`), Xiaomi `0xFCC0` service data (`src/diting/decoders/xiaomi.py`, `src/diting/ble.py`), and polish BLE `Closest` / `Printer` / `services` display (`src/diting/ble.py`, `src/diting/tui/app.py`, `src/diting/i18n.py`).
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` first, add unit/regression tests covering every fix, and verify mutation sensitivity.
- [x] Bump version to `2.2.3` in `pyproject.toml`, archive `live-selftest-v2-2-3` via `openspec archive live-selftest-v2-2-3 --yes`, and pass full `make check`.
