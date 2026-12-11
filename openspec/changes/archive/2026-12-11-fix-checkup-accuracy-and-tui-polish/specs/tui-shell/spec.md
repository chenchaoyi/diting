## ADDED Requirements

### Requirement: TUI BLE warm-up and Bonjour peer vendor inheritance
`DiagnosticsPanel.update_environment_ble()` SHALL display a warm-up message when `permission_state` is `"unknown"` instead of claiming permission is missing, and `BonjourPanel` SHALL borrow known vendors across sibling services announcing the same normalized host.

#### Scenario: Same-host SSH service inherits sibling Apple vendor
- **WHEN** a host announces both an `Apple, Inc.` AirPlay service and an `SSH` service with `vendor=None`
- **THEN** the `SSH` row displays `Apple, Inc.` instead of `(unknown)`
