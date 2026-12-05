# Change: Extract shared `diting.oui` module and split Swift helper with Python-only BLE classification

## Why

1. Shared IEEE OUI registry loading (`load_ouis`, `load_ouis_layered`, `lookup_oui_vendor`) currently lives inside `src/diting/ble.py`, forcing `network.py`, `mdns.py`, and `lan.py` to depend on the 2,200-line BLE module just to resolve a MAC address vendor.
2. `helper/Sources/diting-tianer/main.swift` has grown past 3,000 lines combining Wi-Fi scan, BLE scan, camera capture, status/notify probes, Wi-Fi association, and AppKit onboarding UI in one file, while duplicating BLE advertisement classification (`BLEAdParser`) already canonically owned by Python `src/diting/ble.py:detect_advertisement()` and golden-verified in `fixtures/ble-decoder-fixtures.json`.

## What Changes

- Extract `src/diting/oui.py` owning multi-tier OUI loading and lookup (`_OUIS_PATH`, `_OUIS_MA_M_PATH`, `_OUIS_MA_S_PATH`, `_load_oui_cached`, `load_ouis`, `load_ouis_layered`, `_split_mac_octets`, `lookup_oui_vendor`); re-export from `src/diting/ble.py` for full backward compatibility and update `network.py`, `mdns.py`, and `lan.py` to import from `.oui`.
- Split `helper/Sources/diting-tianer/main.swift` into cohesive Swift source files under `helper/Sources/diting-tianer/` (`Disclaim.swift`, `WiFiScan.swift`, `BLEScan.swift`, `CameraCommands.swift`, `StatusAndNotify.swift`, `WiFiAssociate.swift`, `AppDelegate.swift`, `main.swift`).
- Remove duplicate `BLEAdParser` / `BLEDetection` from Swift `BLEScan.swift` so `ble-scan` acts as a pure Schema-4 raw byte passthrough (`manufacturer_id`, `manufacturer_hex`, `service_uuids`, `service_data`, `tx_power_dbm`, `solicited_service_uuids`, `overflow_service_uuids`); Python `ble.py` remains the single canonical classifier via `detect_advertisement()` while continuing to accept optional `type` / `device_class` fields from older helper binaries.
- Update `helper/README.md`, `docs/zh/HELPER.md`, `tests/TESTING.md`, and `docs/zh/TESTING.md`.

## Impact

- Affected specs: `macos-helper`
- Affected code: `src/diting/oui.py`, `src/diting/ble.py`, `src/diting/network.py`, `src/diting/mdns.py`, `src/diting/lan.py`, `helper/Sources/diting-tianer/*.swift`, `helper/README.md`, `docs/zh/HELPER.md`, `tests/test_oui_multitier.py`, `tests/test_ble.py`
