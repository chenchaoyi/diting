# remote-camera Specification

## Purpose

Operator-initiated, opt-in remote camera snapshot and streaming capability over the encrypted companion channel, including session liveness auto-stop, auditability, and honest hardware limits.

## Requirements

### Requirement: Remote camera capture SHALL be operator-initiated from the paired phone
The desktop SHALL NOT capture the camera on its own schedule. A capture session
SHALL begin only when the paired phone sends a sealed `camera.start` command over
the companion channel, and the desktop SHALL treat capture as a foreground
operator action, not background telemetry.

#### Scenario: No phone command, no capture
- **WHEN** the desktop daemon is running, paired, and camera-enabled, but no `camera.start` command has been received
- **THEN** the camera is never opened and no frames are captured

#### Scenario: Phone starts a session
- **WHEN** the phone sends a valid, unexpired `camera.start` command and the camera capability is enabled
- **THEN** the desktop opens a session and begins emitting sealed still frames at the configured cadence

### Requirement: Camera capture SHALL be off by default and enabled only by an explicit foreground grant
The camera capability SHALL be disabled by default. Enabling it SHALL require an
explicit desktop action (`diting companion camera on`) that performs a foreground
test capture so the macOS camera TCC prompt can be surfaced and resolved. If the
grant is denied, enabling SHALL fail loudly and the capability SHALL remain off.
A camera-off or unpaired daemon SHALL be fully inert — it SHALL NOT poll the
command route.

#### Scenario: Enabling surfaces the grant
- **WHEN** the operator runs `diting companion camera on` for the first time
- **THEN** a foreground test capture runs, the macOS camera prompt appears, and the capability is marked enabled only if the grant resolves to authorized

#### Scenario: Denied grant leaves it off
- **WHEN** the operator denies the camera prompt during enable
- **THEN** the command reports the denial, the capability stays disabled, and the daemon does not poll for camera commands

#### Scenario: Disabled daemon is inert
- **WHEN** the camera capability is off (or the desktop is unpaired)
- **THEN** the daemon performs no command polling and opens no camera route

### Requirement: A session SHALL run until the operator closes it or the phone's liveness heartbeat lapses
A session SHALL have no fixed frame count or wall-clock cap. It SHALL end when
either an explicit `camera.stop` command arrives, or no `camera.keepalive` (or
`stop`) command is seen within a bounded liveness timeout. The phone SHALL send
`camera.keepalive` at a shorter interval than the timeout while its viewer is in
the foreground, and SHOULD stop sending keepalives when the viewer is
backgrounded so the session tracks operator attention.

#### Scenario: Operator closes the viewer
- **WHEN** the operator closes the camera viewer on the phone and the phone sends `camera.stop`
- **THEN** the desktop ends the session promptly and stops capturing

#### Scenario: Phone vanishes mid-session
- **WHEN** the phone is killed, backgrounded, or loses network during a session and its keepalives stop arriving
- **THEN** the desktop auto-stops the session within the liveness timeout rather than capturing indefinitely

### Requirement: Every session SHALL be recorded as an audit event on both ends
Session start and session stop SHALL each emit a `camera_session` event (an
ordinary sealed companion event carrying session metadata such as phase, frame
count, and stop reason) that syncs to the phone and persists in the durable
report. Frame payloads SHALL NEVER enter the event log or the durable report —
only the session metadata does.

#### Scenario: Start and stop are audited
- **WHEN** a session starts and later stops
- **THEN** a `camera_session` start event and a `camera_session` stop event are emitted, sync to the phone, and appear in the durable report

#### Scenario: Frames are not logged
- **WHEN** frames are captured during a session
- **THEN** no frame bytes appear in the event log or the durable report; frames travel only over the ephemeral media route

### Requirement: Frames SHALL be sealed end-to-end and the desktop SHALL state capture limits honestly
Each frame SHALL be sealed under the channel key so the relay stores only
ciphertext. The feature SHALL NOT suppress or misrepresent the Mac's hardware
capture indicator, SHALL NOT claim capabilities the fixed built-in camera lacks
(no pan/tilt/zoom, single camera), and the phone UI SHALL state the running-cost
limits (battery drain, thermals, the always-lit hardware LED) plainly rather than
imply a covert capture.

#### Scenario: Relay never sees plaintext frames
- **WHEN** a sealed frame transits the relay
- **THEN** the relay stores and forwards ciphertext only and cannot recover the image

#### Scenario: Honest limits, not covert capture
- **WHEN** a session is active
- **THEN** the Mac's hardware capture indicator is lit (not suppressed) and the phone UI states the running costs and the fixed-lens limits rather than presenting the feed as covert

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

### Requirement: Remote camera sessions restart seamlessly when capture preset changes
When an active `CameraSessionDriver` receives a `camera.start` command whose clamped capture parameters (`interval_s`, `width`, `height`, `quality`) differ from the currently running stream, the driver SHALL close the current stream and open a new stream with the requested parameters rather than treating the command as a no-op keepalive.

#### Scenario: Changing FPS preset mid-session restarts the stream
- **WHEN** an active remote camera session streaming at `interval_s=1.0` receives a valid `camera.start` with `interval_s=0.2`
- **THEN** the previous stream is closed and a new stream is opened with `interval_s=0.2`

### Requirement: Camera pump SHALL clean up active state when helper subprocess exits after emitting frames
When `CameraSessionDriver._run_pump` reaches EOF because the underlying `camstream` subprocess has exited (`_proc.poll() is not None`), it SHALL transition `_active` to `False`, clear `_stream`, close the stream, and emit the `"stopped"` audit event even when one or more frames were previously forwarded.

#### Scenario: Helper subprocess crashes after forwarding frames
- **WHEN** a `CamStream` forwards one frame and its underlying process then exits unexpectedly
- **THEN** `CameraSessionDriver` cleans up `_active = False` and emits a `"stopped"` audit event

### Requirement: Mutating `companion camera` actions SHALL exit non-zero when unpaired and classify non-TCC failures honestly
`diting companion camera on` and `diting companion camera off` SHALL exit with code 1 (structured JSON error under `--json`) when no companion is paired, while `diting companion camera status` continues to exit 0. When `enable_camera()` fails with `status == "not_paired"` or `status == "error"`, the CLI SHALL emit a message matching that cause instead of reporting a System Settings → Camera permission denial.

#### Scenario: Unpaired camera on/off exits 1
- **WHEN** the user runs `diting companion camera on` or `diting companion camera off` while unpaired
- **THEN** the command emits an error and exits with code 1

#### Scenario: Generic camera error does not blame TCC denial
- **WHEN** `enable_camera()` returns `(False, "error", None)`
- **THEN** the error message reports a camera test capture failure rather than claiming System Settings permission denial

### Requirement: Remote-camera streaming SHALL use a 1-slot latest-frame mailbox, full-duplex WebSocket delivery with Keep-Alive fallback, self-healing keepalives, and closed-loop ABR
`CameraSessionDriver` SHALL decouple helper `camstream` pipe draining from network transmission using a 1-slot latest-frame mailbox so slow network links drop intermediate frames rather than accumulating multi-second pipe latency. When a desktop companion WebSocket session is active, `CompanionSink.send_frame` SHALL transmit sealed `{kind: "media", envelope}` frames directly over the WebSocket, await socket drain completion so upload latency drives closed-loop ABR, and fall back to a persistent `HTTPSConnection` Keep-Alive pool on WebSocket stall or disconnect; inbound WebSocket `{kind: "command", envelope}` messages SHALL be unsealed directly into the command queue, deduplicated by `cmd_id` against HTTP `/command` fallback copies, and dispatched without blocking behind in-flight HTTP `/command` polls. `CameraSessionDriver` SHALL auto-recover an inactive session when a `camera.keepalive` arrives carrying `args` while `camera_enabled` is true, and downshift capture dimensions to `480x270` when consecutive frame uploads exceed `1.1s`. `CamStream.frames()` and `CamStream.close()` SHALL NOT raise `ValueError: I/O operation on closed file` on concurrent teardown.

#### Scenario: Slow uplink drops intermediate frames via 1-slot mailbox without pipe backlog
- **WHEN** `camstream` emits frames 1, 2, 3, and 4 while frame 1 is still uploading over a slow link
- **THEN** the sender transmits frame 1 followed immediately by the newest frame 4, skipping stale frames 2 and 3

#### Scenario: Direct WebSocket command and media path bypasses cold HTTP polling
- **WHEN** a paired desktop has an active companion WebSocket and receives a sealed `{kind: "command", envelope}` containing `camera.start`
- **THEN** `CameraSessionDriver` starts immediately without an HTTP `/command` round-trip and streams `{kind: "media", envelope}` frames over the WebSocket

#### Scenario: WebSocket command fast-path bypasses stalled HTTP polling and deduplicates dual-sent commands
- **WHEN** a paired desktop has an active companion WebSocket, an idle HTTP `/command` poll is stalled for several seconds, and a sealed `{kind: "command", envelope}` containing `camera.start` arrives over WebSocket (followed later by a duplicate HTTP copy with the same `cmd_id`)
- **THEN** `CameraSessionDriver` starts immediately without waiting for the stalled HTTP poll, and ignores the duplicate `cmd_id`

#### Scenario: Concurrent stream close during frame iteration does not raise ValueError
- **WHEN** `CamStream.close()` is invoked from another thread while `CamStream.frames()` is reading helper stdout
- **THEN** `CamStream.frames()` exits cleanly without raising `ValueError: I/O operation on closed file`
