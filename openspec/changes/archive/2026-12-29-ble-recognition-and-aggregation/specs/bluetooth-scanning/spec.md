# Delta for bluetooth-scanning

## ADDED Requirements

### Requirement: Multi-packet BLE advertisement union and specificity preservation
`_build_device()` SHALL deduplicate and union `services`, `solicited_service_uuids`, and `overflow_service_uuids` across consecutive advertisements from the same identifier, SHALL merge `service_data` by normalized UUID key, SHALL preserve Complete Local Names over truncated Shortened Local Names and real names over ephemeral tokens, SHALL classify using the merged fields, and SHALL NOT allow a generic advertisement type to downgrade a more specific hardware model already resolved for that identifier.

#### Scenario: Alternating ADV_IND and SCAN_RSP preserve all services and specific model
- **WHEN** an identifier emits packet 1 with `services=["180A", "180A"]` and `manufacturer_hex` decoding to `AirPods Pro 2`, followed by packet 2 with `services=["180F"]` and a 2-byte `Find My target` payload
- **THEN** the resulting `BLEDevice` has deduplicated `services == ("180A", "180F")`, keeps `type == "AirPods Pro 2"`, and has `device_class == "Audio"`

### Requirement: Anti-overmerge BLE display clustering and authoritative identity fusion
`merge_for_display()` SHALL fuse devices sharing an authoritative static identity (`service_data_identity()` such as MiBeacon MAC, `ruuvi.mac`, or iBeacon `(uuid, major, minor)`) regardless of RSSI, SHALL collapse same-vendor devices with identical non-ephemeral personalized names within `±25 dB`, SHALL NOT collapse concurrently active unnamed devices whose advertising lifespans overlap or whose cryptographic payload discriminators (`ms_cdp.device_hash`, `nearby_info.appleid_hash`, `find_my.key_fragment`) disagree, and SHALL enforce service-UUID Jaccard overlap matching `_fingerprint_matches()`. `_fold_cluster()` SHALL select a sticky earliest-`first_seen` representative identifier so RSSI jitter does not churn `BLEHistory` or TUI selection.

#### Scenario: Simultaneously active office Windows PCs do not collapse into one row
- **WHEN** two unnamed Microsoft CDP beacons with distinct `device_hash` values advertise concurrently over overlapping timestamps within 5 dB of each other
- **THEN** `merge_for_display()` keeps them as 2 separate rows (`merged_count == 1` each)

#### Scenario: Same personalized AirPods name collapses across left/right/case RSSI spread
- **WHEN** two Apple advertisements both carry `name="Alex's AirPods Pro"` at `-35 dBm` and `-47 dBm`
- **THEN** `merge_for_display()` folds them into a single row with `merged_count == 2`

### Requirement: Connected peripheral disconnect and reconnect transitions
`BLEPoller._detect_transitions()` SHALL emit a `BLEDeviceLeftEvent` when a previously seen connected peripheral disappears from `self._connected` and SHALL allow a subsequent reconnection of that identifier to emit a fresh `BLEDeviceSeenEvent`.

#### Scenario: Connected peripheral disconnects and reconnects
- **WHEN** a connected peripheral is seen on tick 1, removed from `_connected` on tick 2, and re-added to `_connected` on tick 3
- **THEN** `BLEPoller` emits `BLEDeviceSeenEvent` on tick 1, `BLEDeviceLeftEvent` on tick 2, and a fresh `BLEDeviceSeenEvent` on tick 3

### Requirement: BLE list sort cycling
The BLE view SHALL support `s` sort cycling across `rssi` (default), `seen` (most recently heard), `vendor`, and `name`, with `s Sort` surfaced in the footer when the BLE view is active.

#### Scenario: Cycling sort mode on the BLE view
- **WHEN** the user is on the BLE view and presses `s`
- **THEN** the BLE list re-sorts to the next sort mode and updates the panel subtitle and status hint

### Requirement: Anonymous BLE presence gate requires sustained observation
The gated path for anonymous advertisements (`name is None`, `presence_gate_s > 0`) SHALL graduate an identifier to PRESENT only when `(dev.last_seen - dev.first_seen).total_seconds() >= presence_gate_s`. A single-packet anonymous ghost whose `last_seen == first_seen` SHALL NOT graduate before TTL eviction and SHALL expire silently with no `BLEDeviceSeenEvent` and no `BLEDeviceLeftEvent`.

#### Scenario: Single-packet anonymous ghost expires silently even when ttl_s > presence_gate_s
- **WHEN** an anonymous device emits a single packet at `t=0` (`first_seen == last_seen == t=0`) with `presence_gate_s=5.0` and `ttl_s=30.0`, and ticks run at `t=6s` and `t=35s`
- **THEN** `BLEPoller` emits zero `BLEDeviceSeenEvent` and zero `BLEDeviceLeftEvent`
