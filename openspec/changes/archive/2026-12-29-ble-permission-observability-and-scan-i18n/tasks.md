# Tasks

- [x] 1. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with test plan rows for checkup BLE permission diagnostics, `scan` human error localization, and `session_meta`/`analyze` Bluetooth permission reporting.
- [x] 2. Update `src/diting/camera_checkup.py` (`_collect_ble_devices`) and `src/diting/cli/checkup_cmd.py` (`_localize_checkup_text`) to surface and localize non-granted/unavailable Bluetooth states during room checkup.
- [x] 3. Update `src/diting/cli/sensors_cmd.py` (`_scan_ble` + `_localize_scan_error`) and `src/diting/i18n.py` (EN/ZH catalog parity) so `diting scan` human output translates sensor errors while `--json` stays stable English.
- [x] 4. Record read-only `permissions.bluetooth` in `src/diting/capture.py` and `src/diting/tui/app.py`, and render Bluetooth permission + ungranted zero-event BLE verdict in `src/diting/analysis/render.py`.
- [x] 5. Add unit tests covering all new behaviors (including EN/ZH parity and mutation sanity check) and run `make check` + `python3 scripts/openspec_check.py --changes`.
