# Change: ble-deep-identification

## Why

Real-world BLE scans in home and office environments still leave a large fraction of peripherals as generic vendor names or `(unknown)` because bundled Bluetooth SIG tables lack Appearance values, 128-bit vendor service UUID coverage is minimal, standard 16-bit GATT services do not infer a device type, and high-density ecosystems (Apple AirPods/Beats Proximity Pairing `0x07`, Xiaomi MiBeacon `0xFE95`, Google Fast Pair `0xFE2C`, BTHome `0xFCD2`, Matter `0xFFF6`, SwitchBot `0xFD3D`) lack structured decoders.

## What Changes

- Refresh official Bluetooth SIG assigned-number tables (`bluetooth_vendors.json`, `bluetooth_member_uuids.json`, `bluetooth_gatt_services.json`) and add official `bluetooth_appearances.json` via `scripts/update_vendors.py` and `scripts/sync_protocol.py`.
- Expand curated 128-bit vendor service UUIDs (`_LONG_MEMBER_UUIDS`), brand name patterns (`_NAME_PATTERN_VENDORS`), and standard 16-bit GATT service / ecosystem type detection in `detect_advertisement()`.
- Upgrade Apple Continuity (`apple_continuity.py`) to decode AirPods/Beats Proximity Pairing (`0x07` model IDs + L/R/case battery & lid/charging flags) and Vision Pro / HomeKit / Hey Siri / Nearby Action labels.
- Add dedicated non-raising decoders for Xiaomi MiBeacon (`0xFE95` product ID catalog + MAC), Google Fast Pair (`0xFE2C` model ID / account key filter), BTHome v2 (`0xFCD2`), and Matter commissioning (`0xFFF6`).
- Regenerate canonical `ble-decoder-fixtures.json` and `manifest.json` so `diting-mobile` stays byte-for-byte aligned.
