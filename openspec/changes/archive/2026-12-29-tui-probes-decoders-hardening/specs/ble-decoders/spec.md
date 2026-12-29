## ADDED Requirements

### Requirement: MiBeacon `0x1019` door/window decoder SHALL treat timeout-left-open (`0x02`) as open
`mibeacon.py` SHALL decode object `0x1019` byte values `0x00` (open) and `0x02` (not closed after timeout) as `mibeacon.door_open = True` (setting `mibeacon.door_timeout = True` for `0x02`), `0x01` as `mibeacon.door_open = False`, and ignore unknown byte values.

#### Scenario: MiBeacon 0x1019 timeout-open state decodes as open
- **WHEN** a MiBeacon frame carries object `0x1019` with value `0x02`
- **THEN** the decoder emits `mibeacon.door_open = True` and `mibeacon.door_timeout = True`
