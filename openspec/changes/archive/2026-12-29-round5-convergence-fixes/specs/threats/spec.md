## ADDED Requirements

### Requirement: Headless `CaptureEngine` SHALL feed active BLE devices into `ThreatEngine` on `network_change`
`CaptureEngine._fire_network_change()` SHALL mirror the TUI by forwarding currently active BLE device payloads to `self._threat_engine.observe_active_ble()`, so continuously carried trackers trigger `follows_you` in headless `diting stream` and `diting capture` sessions without requiring TTL expiry.

#### Scenario: Headless network_change updates ThreatEngine with active BLE devices
- **WHEN** `CaptureEngine` observes an active tracker in `_latest_ble` and fires `_fire_network_change()`
- **THEN** `ThreatEngine.observe_active_ble()` records the tracker in the new location epoch
