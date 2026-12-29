## ADDED Requirements

### Requirement: InsightEngine SHALL discard arrivals inside the network_change grace window and ThreatEngine SHALL track active BLE presence safely
`InsightEngine.observe()` SHALL drop `first_time` arrivals whose timestamp falls within `_NETWORK_CHANGE_GRACE_S` after `_last_network_change` so baseline new-subnet discovery cannot trigger delayed `new_device_cluster` alerts. `ThreatEngine` SHALL guard against non-string `device_type` values and provide `observe_active_ble()` for continuously carried BLE devices across `network_change` epochs.

#### Scenario: New-subnet arrivals during grace window do not fire delayed new_device_cluster
- **WHEN** three `first_time` LAN arrivals occur 5 s after a `network_change`
- **THEN** `InsightEngine.collect()` at `t + 40 s` does NOT fire `new_device_cluster`
