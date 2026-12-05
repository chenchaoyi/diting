## ADDED Requirements

### Requirement: Golden cross-language BLE decoder vectors
The BLE decoder suite SHALL validate its runtime `decode_all()` and `detect_advertisement()` outputs against the committed `ble-decoder-fixtures.json` golden vectors covering iBeacon, Eddystone (UID/URL/TLM/EID), Apple Continuity (Nearby Info, Find My, Handoff), Microsoft CDP, Ruuvi Format 5, Xiaomi/Huami, generic manufacturer fallback, SmartTag, and Tile.

#### Scenario: Decoder regression is caught by golden fixture check
- **WHEN** `tests/test_decoders.py::test_golden_ble_decoder_fixtures_match_runtime` runs
- **THEN** every vector's decoded dictionary and `(type, device_class)` tuple matches the committed fixture exactly
