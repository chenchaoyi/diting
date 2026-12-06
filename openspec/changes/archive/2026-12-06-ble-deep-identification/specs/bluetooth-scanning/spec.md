## ADDED Requirements

### Requirement: Official Bluetooth SIG Appearance table and expanded vendor UUIDs SHALL be bundled offline
`scripts/update_vendors.py` SHALL fetch official Bluetooth SIG `appearance_values.yaml` into `src/diting/data/bluetooth_appearances.json` (keyed by decimal 16-bit `(category << 6) | subcategory` code) alongside refreshed company ID, member UUID, and GATT service tables, and `scripts/sync_protocol.py` SHALL mirror it to `diting-mobile`. `detect_advertisement()` SHALL additionally classify standard GATT & ecosystem service UUIDs (HID `1812`, Heart Rate `180D`, Fitness `1826`, LE Audio / Auracast `184E`/`1852`/`1853`, Matter `FFF6`, Google Fast Pair `FE2C`, Xiaomi MiBeacon `FE95`, BTHome `FCD2`, SwitchBot `FD3D`, Qingping `FDCD`) when no higher-priority manufacturer format matches.

#### Scenario: Standard HID peripheral with no vendor CID
- **WHEN** an advertisement omits `manufacturer_id` and `name`, and advertises 16-bit service UUID `1812`
- **THEN** `detect_advertisement()` classifies `type="HID peripheral"` instead of `(None, None)`

#### Scenario: Bluetooth SIG Appearance lookup
- **WHEN** `load_appearances()` resolves code `961` (`(0x00F << 6) | 0x01`)
- **THEN** it returns `"Keyboard"`
