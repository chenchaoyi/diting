## ADDED Requirements

### Requirement: Companion protocol SHALL support additive mobile feedback commands and silent `lan_snapshot` events
`validate_command()` and `command.schema.json` SHALL accept `"familiarity.trust"` and `"alert.mute"` alongside `"camera.start"`, `"camera.keepalive"`, and `"camera.stop"`. `EVENT_SPEC` and `event.schema.json` SHALL accept `"lan_snapshot"` (`subnet`, `gateway_ip`, `hosts` array of host objects, optional `ssid`), and `coarse_category("lan_snapshot")` SHALL return `None` so it never triggers an APNs push.

#### Scenario: Feedback commands validate under v3 command schema
- **WHEN** a mobile client seals a command with `"cmd": "familiarity.trust"` or `"cmd": "alert.mute"`
- **THEN** `validate_command()` accepts it and `build_command_schema()` enumerates both verbs

#### Scenario: `lan_snapshot` validates and triggers no APNs doorbell
- **WHEN** the desktop emits a `lan_snapshot` event via `offer_silent()`
- **THEN** `validate_event()` accepts it and the relay envelope carries no APNs push category
