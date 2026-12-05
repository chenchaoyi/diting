## ADDED Requirements

### Requirement: Cross-repo sync script and BLE decoder golden fixtures
The canonical protocol generator SHALL emit `fixtures/ble-decoder-fixtures.json` (hash-pinned in `manifest.json`) capturing canonical BLE advertisement inputs alongside expected `decode_all()` and `detect_advertisement()` outputs, and `scripts/sync_protocol.py` SHALL regenerate, sync protocol and shared BLE/OUI JSON assets into a sibling mobile checkout, and support `--check` drift detection.

#### Scenario: Regenerating and syncing into a mobile checkout
- **WHEN** a contributor runs `python3 scripts/sync_protocol.py --mobile-dir <path>`
- **THEN** the protocol artifacts (including `fixtures/ble-decoder-fixtures.json` and `manifest.json`) and shared BLE/OUI JSON tables are copied to `<path>` and `--check` exits 0 once synced
