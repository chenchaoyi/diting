# remote-camera Delta Specification

## ADDED Requirements

### Requirement: Camera pump SHALL clean up active state when helper subprocess exits after emitting frames
When `CameraSessionDriver._run_pump` reaches EOF because the underlying `camstream` subprocess has exited (`_proc.poll() is not None`), it SHALL transition `_active` to `False`, clear `_stream`, close the stream, and emit the `"stopped"` audit event even when one or more frames were previously forwarded.

#### Scenario: Helper subprocess crashes after forwarding frames
- **WHEN** a `CamStream` forwards one frame and its underlying process then exits unexpectedly
- **THEN** `CameraSessionDriver` cleans up `_active = False` and emits a `"stopped"` audit event
