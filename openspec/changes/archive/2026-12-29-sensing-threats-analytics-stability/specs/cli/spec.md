## ADDED Requirements

### Requirement: BLE surveillance checkup SHALL exclude connected/named AirPods and Apple 0x12 AirPods beacons
`assess_ble_surveillance()` SHALL exclude connected peripherals and non-tracker Apple devices identified by `name`, `type`, `device_class`, or Apple `0x12` status byte hardware class `3` (AirPods) from `tracker` findings.

#### Scenario: User's own AirPods Pro broadcasting Find My 0x12 is not flagged as a tracker
- **WHEN** `assess_ble_surveillance()` evaluates an advertising or connected device named `Chaoyi's AirPods Pro` carrying an Apple `0x12` Find My payload
- **THEN** it returns `None` instead of a high-confidence tracker finding
