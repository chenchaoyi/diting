## ADDED Requirements

### Requirement: `_health_line` RSSI boundaries and vocabulary SHALL align identically with `_link_score`
`_health_line()` SHALL classify `rssi < -75` as `weak signal {dbm} dBm` and `-75 <= rssi < -67` as `usable signal {dbm} dBm`, matching `_link_score()`'s exact boundaries and vocabulary across `-67`, `-68..-74`, and `-75 dBm`.

#### Scenario: -67, -68, -75, and -76 dBm match between Current link and Roam score
- **WHEN** current RSSI is `-67 dBm`, `-68 dBm`, `-75 dBm`, or `-76 dBm`
- **THEN** `_health_line()` reports OK at `-67 dBm`, `usable signal` at `-68` and `-75 dBm`, and `weak signal` at `-76 dBm`, matching `_link_score()`
