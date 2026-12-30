# companion-sync Specification

## Purpose

Defines desktop-to-mobile companion sync push hints and APNs priority semantics between `CompanionSink`, `RelayClient`, and the blind Cloudflare Worker relay.

## Requirements

### Requirement: Companion push hints SHALL mark APNs time-sensitive only for critical security threats
`CompanionSink` SHALL set `push.critical = true` only for `insight` events whose `severity` is `"critical"`, and the relay's `buildPushPayload()` SHALL emit `interruption-level: "time-sensitive"` solely when `opts.critical` is truthy so informational insights (`band_steering`, `latency_without_loss`, `camera_session`) deliver as `"active"` without breaking iOS Focus/Sleep modes.

#### Scenario: Critical security insight triggers time-sensitive APNs
- **WHEN** `CompanionSink` forwards an `insight` with `severity: "critical"` (e.g. `evil_twin`)
- **THEN** the relay request includes `push.critical: true` and the APNs payload sets `interruption-level: "time-sensitive"`

#### Scenario: Non-critical insight stays active
- **WHEN** `CompanionSink` forwards an `insight` with `severity: "info"` (e.g. `band_steering`)
- **THEN** `push.critical` is omitted and the APNs payload sets `interruption-level: "active"`

### Requirement: Companion `alert.mute` with non-positive duration SHALL unmute active rules
`apply_feedback_command()` SHALL clear any active mute for `alert:<code>` (and bare `<code>`) via `FamiliarityStore.unmute()` and flush state to disk when receiving an `alert.mute` command with `duration_s <= 0`.

#### Scenario: Mobile unmutes a previously muted alert code
- **WHEN** `apply_feedback_command()` receives `{"cmd": "alert.mute", "args": {"code": "latency_spike", "duration_s": 0}}` while `alert:latency_spike` is muted
- **THEN** `FamiliarityStore.is_muted("alert:latency_spike")` immediately returns `False` and `apply_feedback_command()` returns `True`

### Requirement: Revoked companion channels return 403 on read paths and purge aged APNs fallback tokens
When a channel has been explicitly unpaired and recorded in `revoked_channels`, `GET` read endpoints SHALL return HTTP `403` rather than `404`, and scheduled cleanup SHALL clear `channels.apns_token` whenever its backing `push_devices` row ages out.

#### Scenario: GET on unpaired channel returns 403
- **WHEN** a channel is deleted via `DELETE /v1/channel/:id` and a client subsequently calls `GET /v1/channel/:id`
- **THEN** the relay responds with HTTP `403` (`channel revoked`)

### Requirement: Interactive TUI detaches companion timers on unpair or HTTP 403 revocation
When the companion channel is unpaired externally or revoked by the relay (HTTP `403`), `CompanionSink.drain_commands()` and `RelayClient.poll_commands()` SHALL immediately return empty without network I/O, and `DitingApp` SHALL detach the companion sink and stop its flush/camera timers.

#### Scenario: TUI stops companion polling after HTTP 403 revocation
- **WHEN** `RelayClient` marks `auth_rejected = True` after receiving HTTP `403`
- **THEN** `DitingApp` detaches `_companion_sink` on the next tick and stops polling the revoked channel

### Requirement: Companion Modal Pre-Save Relay Validation and Camera CLI JSON Mode
`CompanionScreen` SHALL validate `qr_uri()` before persisting a newly generated pairing state or reloading the app sink, and `diting companion camera` SHALL support `--json` for `status`, `on`, `off`, and error responses.

#### Scenario: Malformed DITING_COMPANION_RELAY when opening Companion modal
- **WHEN** `DITING_COMPANION_RELAY` is set to a non-HTTP(S) URL and the Companion modal composes while unpaired
- **THEN** no pairing file is written to disk and the modal renders an inline error without crashing

### Requirement: Companion runtime SHALL dispatch all v4 control commands outside camera frame locks and hot-reload pairing changes
`CameraSessionDriver.tick()` SHALL dispatch both `FEEDBACK_COMMANDS` and `CONTROL_COMMANDS` (`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, `lan.port_scan`) after releasing its internal stream lock, `CaptureEngine` and `DitingApp` SHALL wire `on_checkup_run` to emit a schema-valid `checkup_result` plus immediate `command_ack` flush, `LanSnapshotThrottle.force_next()` SHALL bypass snapshot throttling after `lan.refresh` or device metadata edits, and `CaptureEngine` SHALL hot-reload `CompanionSink` when `diting-companion.json` is created, rotated, or removed while running.

#### Scenario: Paired daemon executes v4 control commands and hot-reloads pairing
- **WHEN** a paired mobile client sends `lan.refresh`, `device.alias`, `lan.port_scan`, `lan.wol`, or `checkup.run` (or the user pairs/re-pairs while `diting daemon` is running)
- **THEN** the desktop executes the command without holding the camera frame lock, flushes `command_ack` (and `checkup_result` or refreshed `lan_snapshot`) immediately, and adopts new `diting-companion.json` credentials without requiring a daemon restart
