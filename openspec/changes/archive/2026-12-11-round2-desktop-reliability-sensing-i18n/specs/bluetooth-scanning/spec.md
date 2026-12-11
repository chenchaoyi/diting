## ADDED Requirements

### Requirement: Unnamed BLE transition cluster type isolation
`BLEPoller` transition clustering SHALL match `merge_for_display` by requiring unnamed advertisements (`name is None`) to match both `type` and `device_class` before joining an existing cluster, and SHALL terminate the helper subprocess if `stop()` races with spawn.

#### Scenario: Unnamed AirTag near unnamed iPhone
- **WHEN** an unnamed AirTag advertises within 10 dB of an active unnamed iPhone cluster
- **THEN** the AirTag is assigned its own cluster rather than collapsing into the iPhone cluster.
