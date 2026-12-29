# Tasks: Round 2 Live Convergence Fixes

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with Round 2 live convergence coverage entries.
- [x] Extend `_ble_discriminator()` for Apple Continuity `0x09`/`0x16`/`0x07` and prevent short-payload `Find My target` unnamed RSSI merges in `src/diting/ble.py`.
- [x] Hide empty `Manufacturer data` section on GATT-service-identified devices in `src/diting/tui/detail_modals.py`.
- [x] Add cached macOS `_local_mac_model()` fallback for `self` host classification in `src/diting/lan.py`.
- [x] Add regression tests in `tests/test_live_r2_convergence.py`, run mutation sanity check, and pass `make check`.
