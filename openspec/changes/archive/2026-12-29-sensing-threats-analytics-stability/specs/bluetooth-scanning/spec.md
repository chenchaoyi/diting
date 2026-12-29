## ADDED Requirements

### Requirement: BLEPoller SHALL expire departed identifiers after a bounded re-arrival cooldown, clamp cluster dwell, and use layered OUI tables
`BLEPoller._detect_transitions()` SHALL suppress short edge-of-range flaps while expiring `_departed_identifiers` / `_seen_identifiers` entries after `_REARRIVAL_COOLDOWN_S` (600 s) so static-UUID devices emit fresh transitions upon multi-hour return. Cluster departures SHALL clamp `seen_for_seconds >= 0.0` using the cluster's earliest `first_seen` and latest `last_seen`. `_assign_to_cluster()` SHALL skip unnamed short 2-byte `Find My target` beacons, and `BLEPoller` SHALL load layered MA-L/MA-M/MA-S OUI tables.

#### Scenario: Static-UUID BLE device returning after cooldown emits fresh seen event
- **WHEN** a static-UUID BLE peripheral departs (`ble_device_left`) and reappears more than 600 s later
- **THEN** `BLEPoller` emits a fresh `BLEDeviceSeenEvent` while still suppressing short `< 600 s` edge-of-range flaps
