# Delta for familiarity-store

## ADDED Requirements

### Requirement: Static decoded BLE sub-identities and exclusion of coarse vendor groups from stable_id
`familiarity_key("ble", ...)` SHALL prefer static decoded sub-identities (`service_data_id`, Ruuvi MAC, iBeacon `(uuid, major, minor)`) over raw dynamic `manufacturer_hex` payloads. `EventLogger` SHALL NOT emit a `stable_id` derived from a coarse `ble:vg:<vendor>` vendor-group key so unrelated devices from the same manufacturer are never linked as one physical device.

#### Scenario: Coarse vendor-group key emits familiarity without stable_id
- **WHEN** `EventLogger.emit_ble_device_seen()` logs an unnamed non-Apple device whose familiarity key resolves to `ble:vg:Samsung`
- **THEN** `familiarity` is recorded, while `stable_id` is omitted from the emitted event payload
