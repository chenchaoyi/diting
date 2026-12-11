## ADDED Requirements

### Requirement: Decoder fidelity and input sanitization
BLE decoders SHALL normalize 128-bit `FCC0` UUIDs in `xiaomi`, abstain on encrypted Eddystone eTLM (`version != 0x00`) and omit the `0x8000` temperature sentinel, sanitize `swift_pair.model` against control characters, and parse extended standard BTHome v2 object IDs (`0x04` pressure, `0x05` illuminance, etc.).

#### Scenario: Encrypted Eddystone eTLM frame
- **WHEN** an `FEAA` TLM frame carries version `0x01`
- **THEN** `eddystone.decode` returns `None` instead of emitting garbage battery or temperature fields.
