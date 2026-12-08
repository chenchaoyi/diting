## ADDED Requirements

### Requirement: Enterprise AP, Audio, Wearable, and Ecosystem BLE Protocols SHALL be decoded and classified
`diting` SHALL include conservative, total decoders for HPE Aruba BLE beacons (`cid 0x011B`), Huawei Nearby (`service_data 0xFDEE`), and Samsung Continuity (`cid 0x0075`), and SHALL exclude `0x011B` and `0x0075` from the generic `manufacturer` fallback decoder. `apple_continuity` SHALL map model ID `0x2720` to `"AirPods Pro 3"`. `detect_advertisement()` SHALL classify:

- Apple Continuity TLV `0x1C` as `"Apple Continuity"`
- HPE Aruba `0x011B` subtype `0x08` as `("Aruba AP beacon", "Access Point")` (and other `0x011B` frames as `("Aruba beacon", "Access Point")`)
- Huawei `0xFDEE` as `("Huawei Nearby", None)`
- Samsung `0x0075` subtype `0x42` (non-SmartTag) as `("Samsung Continuity", None)`
- Huami / Amazfit / Zepp `5A310100/0200/0300` 128-bit UUIDs as `("Amazfit / Zepp", "Wearable")`
- Xiaomi HyperOS `FCC0` / `FDAA` / `FD2D` as `("Xiaomi HyperOS", None)`
- Single-category audio/wearable vendor signatures: Sony (`0x012D`/`FD2A`), Bose (`FEBE`/`FDD2`), Marshall (`0x065A`/`FCCD`), Sennheiser (`FDCE`) as `Audio`; Garmin (`0x0087`) as `Wearable`; OPPO (`0x079A`) as `("OPPO Nearby", None)`.

#### Scenario: AirPods Pro 3 proximity pairing frame
- **WHEN** an Apple `0x004C` Continuity `0x07` frame carries model bytes `27 20`
- **THEN** `decode_all()` emits `apple_proximity.model == "AirPods Pro 3"` and `detect_advertisement()` returns `("AirPods Pro 3", None)`

#### Scenario: HPE Aruba AP BLE beacon
- **WHEN** an advertisement carries `manufacturer_id = 0x011B` with payload starting with `1b0108...`
- **THEN** `decode_all()` emits `aruba.cid == "0x011b"`, `aruba.subtype == "0x08"`, `aruba.frame == "aruba_ap_beacon"` and `detect_advertisement()` returns `("Aruba AP beacon", "Access Point")`

#### Scenario: Huami Amazfit wearable 128-bit service UUID
- **WHEN** an unnamed peripheral advertises service UUID `5A310100-0000-0000-0000-000000000000`
- **THEN** `detect_advertisement()` returns `("Amazfit / Zepp", "Wearable")`

#### Scenario: Huawei FDEE Nearby service data
- **WHEN** an unnamed peripheral advertises `service_data` under UUID `FDEE`
- **THEN** `decode_all()` emits `huawei.service_uuid == "FDEE"` with `huawei.payload_hex` and `detect_advertisement()` returns `("Huawei Nearby", None)`

### Requirement: Digit-less Base64 rotating app tokens SHALL be suppressed by ephemeral-token detection
`is_ephemeral_token_name()` SHALL additionally classify purely alphabetic 20–32 character mixed-case strings with at least 6 case transitions (upper↔lower switches) and no known brand-pattern match as ephemeral tokens, while preserving normal CamelCase product names and vendor-serial names.

#### Scenario: All-letter 25-character Base64 app token
- **WHEN** `is_ephemeral_token_name("NGMeaxtVLKxpmRUpUWHEVroTw")` is evaluated
- **THEN** it returns `True`

#### Scenario: Normal long CamelCase device name is preserved
- **WHEN** `is_ephemeral_token_name("ConferenceRoomSpeaker")` is evaluated
- **THEN** it returns `False`
