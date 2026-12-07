## ADDED Requirements

### Requirement: Single-battery Apple Proximity models and Xiaomi `0xFCC0` service data SHALL decode accurately

The Apple Continuity Proximity Pairing (`0x07`) decoder SHALL emit single-battery telemetry for over-ear/neckband single-battery models rather than fabricating zero right/case percentages, and the Xiaomi decoder SHALL extract validated UTF-8 device names from `0xFCC0` service data.

#### Scenario: AirPods Max Proximity Pairing emits single battery percentage
- **WHEN** `decode_proximity_pairing` receives an Apple Continuity `0x07` frame for a single-battery model (e.g. `0x0A20` AirPods Max)
- **THEN** it emits `apple_proximity.battery_pct` and does not emit bogus `battery_right_pct: 0` or `battery_case_pct: 0`

#### Scenario: Xiaomi `0xFCC0` service data surfaces embedded device name
- **WHEN** a BLE device carries Xiaomi `0xFCC0` service data containing a valid UTF-8 device name (e.g. `Xiaomi 15`)
- **THEN** the Xiaomi decoder emits `xiaomi.device_name` and BLE device resolution uses it when no local name is advertised
