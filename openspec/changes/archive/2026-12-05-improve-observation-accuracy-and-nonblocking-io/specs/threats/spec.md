## ADDED Requirements

### Requirement: ThreatEngine SHALL detect security downgrades on roam and ignore VPN-only router jitter for follows_you epochs
`ThreatEngine.observe()` SHALL evaluate `security_downgrade` on `roam` events carrying a `security` field in addition to `link_state`. A `network_change` event where `previous_ssid`/`new_ssid` and `previous_bssid`/`new_bssid` are present and unchanged (VPN tunnel flap on the same physical AP) or where `previous_router_ip == new_router_ip` SHALL NOT advance the `follows_you` location epoch.

#### Scenario: Same-AP VPN router flip does not trigger follows_you
- **WHEN** an unfamiliar BLE device is seen before and after a `network_change` whose SSID and BSSID are unchanged
- **THEN** `ThreatEngine` does not advance the location epoch and does not fire `follows_you`

### Requirement: InsightEngine SHALL ignore at_launch arrivals for new_device_cluster
`InsightEngine.observe()` SHALL skip arrival events stamped `at_launch: true` so launching diting in a populated room does not fire a spurious `new_device_cluster` insight.

#### Scenario: Launch census does not fire new_device_cluster
- **WHEN** 5 `first_time` nearby BLE arrivals arrive with `at_launch: true`
- **THEN** `InsightEngine.collect()` does not emit `new_device_cluster`
