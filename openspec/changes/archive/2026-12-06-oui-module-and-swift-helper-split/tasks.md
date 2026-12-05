## 1. Implementation

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with OUI standalone module and raw Schema-4 passthrough test entries.
- [x] 1.2 Extract `src/diting/oui.py`, re-export from `src/diting/ble.py`, and point `network.py`, `mdns.py`, and `lan.py` to `.oui`.
- [x] 1.3 Split `helper/Sources/diting-tianer/main.swift` into modular `.swift` files and remove duplicate `BLEAdParser` from `BLEScan.swift`.
- [x] 1.4 Update `helper/README.md` and `docs/zh/HELPER.md` for Schema-4 raw passthrough.
- [x] 1.5 Add unit tests in `tests/test_oui_multitier.py` and `tests/test_ble.py`, verify `(cd helper && swift build)` and `make check`.
