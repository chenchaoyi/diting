## ADDED Requirements

### Requirement: BLE classification and cooldown expiry SHALL classify AirPods Find My beacons accurately and prevent back-dated seen events
`detect_advertisement()` SHALL inspect the Apple Find My `0x12` status byte (`(mfg_bytes[start] >> 4) & 0x03`): device kind `3` (AirPods) SHALL classify as `AirPods` (`Audio`) rather than `AirTag` (`Tracker`). `assess_ble_surveillance()` SHALL guard its `"airtag"` / `"find my tracker"` check against non-tracker Apple devices and AirPods `0x12` status frames. `BLEPoller._detect_transitions()` SHALL only expire an active device's `_departed_identifiers` cooldown entry when `(active.first_seen - left_at) >= 600s`, preventing a device that returned inside the cooldown window from later emitting a back-dated `BLEDeviceSeenEvent`.

#### Scenario: Unnamed AirPods 0x12 beacon is not classified as AirTag or flagged as a tracker
- **WHEN** an advertisement carrying `4c00121930...` (status-byte device kind `3`) is parsed via `BLEPoller.update_from_line()` and passed to `assess_ble_surveillance()`
- **THEN** `BLEDevice.type` is `AirPods` (`device_class == "Audio"`) and `assess_ble_surveillance()` returns `None`

#### Scenario: Static-UUID device returning inside 600 s cooldown does not emit a back-dated seen event later
- **WHEN** a device departs at `t0`, returns at `t0 + 30s`, and remains active past `t0 + 600s`
- **THEN** `_detect_transitions()` does not emit a back-dated `BLEDeviceSeenEvent` with timestamp `t0 + 30s`
