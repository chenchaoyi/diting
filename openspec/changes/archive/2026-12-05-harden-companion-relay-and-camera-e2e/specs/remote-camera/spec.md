## ADDED Requirements

### Requirement: Remote-camera teardown SHALL stop active streams on every exit, disable, reload, and unpair path and reap process groups
`CamStream` SHALL launch the helper in a dedicated POSIX process group (`start_new_session=True`) and terminate/kill the entire process group on `close()`. `CameraSessionDriver` SHALL guard session state with a lock, expose a thread-safe `stop(reason)` method, and be stopped in TUI `on_unmount`, TUI `_reload_companion`, headless `command_poll_loop` cancellation/exit, and whenever `camera_enabled` is turned off on disk (`diting companion camera off` from another process).

#### Scenario: External camera-off stops an active session and halts command polling
- **WHEN** a camera session is active in a running daemon or TUI and `camera_enabled` is flipped to `false` on disk
- **THEN** the next tick stops the active stream and ceases polling `/command`

#### Scenario: Shutdown or reload closes an active stream
- **WHEN** the TUI exits, reloads companion state, or the headless command-poll task is cancelled while a camera session is active
- **THEN** the active `CamStream` is closed promptly

### Requirement: Remote-camera sessions SHALL honour bounded start arguments, use latest-frame media delivery, and emit session audit events
`CameraSessionDriver` SHALL clamp optional `camera.start.args` (`interval_s`, `width`, `height`, `quality`) within safe bounds and pass them when opening the helper stream. On session start and stop, the driver SHALL emit a sealed `insight` audit event (`code: "camera_session"`, `severity: "note"`) carrying session phase, frame count, and stop reason without any frame bytes. The relay `/media` route SHALL enforce a short TTL (30 s) and latest-frame replace semantics so reopening the camera viewer never replays stale frames or builds a FIFO backlog, and `/command` SHALL prune expired rows and overwrite sequence collisions on insert.

#### Scenario: Latest-frame media delivery replaces unread older frames
- **WHEN** the desktop posts two frames to `/media` before the phone pulls
- **THEN** pulling `/media` returns only the newest frame and leaves the queue empty

#### Scenario: Start and stop emit sealed camera_session audit events
- **WHEN** a camera session starts and later stops
- **THEN** both a started and stopped `camera_session` audit event (with zero frame bytes) are queued on the companion event channel
