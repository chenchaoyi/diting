# Delta for threats

## ADDED Requirements

### Requirement: Track separated personal trackers across epochs without coarse vendor false positives
`ThreatEngine` SHALL track separated personal trackers (`AirTag`, `SmartTag`, `Tile`, `Chipolo`, `Google Find My tracker`) across location epochs even when Apple `0x004C` omits `familiarity`, and SHALL NOT alert `follows_you` on coarse vendor-group identities.

#### Scenario: Separated AirTag seen across two location epochs fires follows_you
- **WHEN** an unnamed `AirTag` (`device_type="AirTag"`, `familiarity=None`) is observed under a stable identifier across two distinct network epochs
- **THEN** `ThreatEngine.collect()` emits a `critical` `follows_you` insight
