## ADDED Requirements

### Requirement: Remote camera sessions restart seamlessly when capture preset changes
When an active `CameraSessionDriver` receives a `camera.start` command whose clamped capture parameters (`interval_s`, `width`, `height`, `quality`) differ from the currently running stream, the driver SHALL close the current stream and open a new stream with the requested parameters rather than treating the command as a no-op keepalive.

#### Scenario: Changing FPS preset mid-session restarts the stream
- **WHEN** an active remote camera session streaming at `interval_s=1.0` receives a valid `camera.start` with `interval_s=0.2`
- **THEN** the previous stream is closed and a new stream is opened with `interval_s=0.2`
