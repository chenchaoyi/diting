## ADDED Requirements

### Requirement: Following-device threat insights SHALL include ordered place breadcrumbs and trustable BLE keys
`ThreatEngine` SHALL record ordered network/scene breadcrumbs (`ssid`, `scene`, `ts`) across location epochs and include `places` plus any non-rotating `trust_key` in `follows_you` insight details so consumers can display which places the device traversed and allow 1-tap trust/ignore of personal gear.

#### Scenario: Device seen across three network epochs emits ordered places list
- **WHEN** an unfamiliar BLE device or tracker is observed across multiple network epochs (`Home-5G` → `Cafe-WiFi` → `Office-5G`)
- **THEN** the resulting `follows_you` insight includes the device display label in its localized summary, ordered `places` breadcrumbs in `detail`, and a `trust_key` when a stable fingerprint is available
