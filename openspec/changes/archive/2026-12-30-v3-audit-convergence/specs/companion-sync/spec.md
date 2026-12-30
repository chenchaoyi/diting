# companion-sync Specification Delta

## ADDED Requirements

### Requirement: Companion runtime SHALL dispatch all v4 control commands outside camera frame locks and hot-reload pairing changes
`CameraSessionDriver.tick()` SHALL dispatch both `FEEDBACK_COMMANDS` and `CONTROL_COMMANDS` (`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, `lan.port_scan`) after releasing its internal stream lock, `CaptureEngine` and `DitingApp` SHALL wire `on_checkup_run` to emit a schema-valid `checkup_result` plus immediate `command_ack` flush, `LanSnapshotThrottle.force_next()` SHALL bypass snapshot throttling after `lan.refresh` or device metadata edits, and `CaptureEngine` SHALL hot-reload `CompanionSink` when `diting-companion.json` is created, rotated, or removed while running.

#### Scenario: Paired daemon executes v4 control commands and hot-reloads pairing
- **WHEN** a paired mobile client sends `lan.refresh`, `device.alias`, `lan.port_scan`, `lan.wol`, or `checkup.run` (or the user pairs/re-pairs while `diting daemon` is running)
- **THEN** the desktop executes the command without holding the camera frame lock, flushes `command_ack` (and `checkup_result` or refreshed `lan_snapshot`) immediately, and adopts new `diting-companion.json` credentials without requiring a daemon restart
