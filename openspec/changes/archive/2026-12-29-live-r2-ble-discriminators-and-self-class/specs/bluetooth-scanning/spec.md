## ADDED Requirements

### Requirement: Unnamed BLE clustering SHALL distinguish Apple Continuity 0x09/0x16/0x07 payloads and avoid merging generic 2-byte Find My target beacons
`_ble_discriminator()` SHALL extract per-device discriminators from Apple Continuity AirPlay Target (`0x09`), Proximity / Nearby Action (`0x16`), and Proximity Pairing (`0x07`) TLVs. `merge_for_display()` SHALL NOT fuzzy-merge unnamed short-payload `Find My target` beacons lacking a cryptographic `findmy:` key fragment.

#### Scenario: Distinct Apple Proximity and Find My target beacons in an office stay separate
- **WHEN** multiple unnamed `Apple Proximity` (`0x16`) devices carry different 8-byte tokens or multiple short 2-byte `Find My target` beacons share a similar RSSI
- **THEN** `merge_for_display()` keeps each distinct device separate instead of collapsing them into a single `(merged N)` row
