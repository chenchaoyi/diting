## ADDED Requirements

### Requirement: Companion bridge SHALL apply mobile feedback commands and silently publish throttled LAN snapshots
When paired with a `FamiliarityStore`, the desktop command poller SHALL apply replay-safe (`cmd_id` + non-expired `exp`) `familiarity.trust` and `alert.mute` commands to `FamiliarityStore`, and SHALL silently publish throttled `lan_snapshot` payloads to the paired phone without triggering APNs notifications.

#### Scenario: Phone trust command silences future newcomer alerts
- **WHEN** the desktop drains a valid `familiarity.trust` command for `ble:0157a1b2c3d4`
- **THEN** `FamiliarityStore` marks the key trusted, flushes to disk, and subsequent sightings classify as `habitual`

#### Scenario: Phone mute command suppresses matching pushes
- **WHEN** the desktop drains a valid `alert.mute` command for `rf_stir` with `duration_s: 3600`
- **THEN** `PushPolicy.should_push()` returns `False` for `rf_stir` payloads during the mute window
