## ADDED Requirements

### Requirement: TUI startup helper readiness SHALL prefer read-only TCC status probes
`_ensure_helper_ready()` SHALL detect helper capabilities via `permission.detect_caps(binary)` and use the read-only `location_status()` and `bluetooth_authorization_status()` probes when supported, falling back to `has_permission()` / `has_bluetooth_permission()` only for older helpers lacking read-only subcommands. This prevents Bluetooth-powered-off states or zero-AP scans from stalling TUI startup or stacking TCC prompts.

#### Scenario: Bluetooth powered off does not stall TUI startup when TCC is authorized
- **WHEN** the helper supports `location-status` and `bluetooth-authorization` and both return `authorized` while the Bluetooth radio is powered off
- **THEN** `_ensure_helper_ready()` returns the helper path immediately without invoking `bluetooth-status` or opening the permission window
