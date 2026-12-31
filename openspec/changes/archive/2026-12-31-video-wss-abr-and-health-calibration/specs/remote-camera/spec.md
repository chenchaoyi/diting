## ADDED Requirements

### Requirement: Remote-camera streaming SHALL use a 1-slot latest-frame mailbox, full-duplex WebSocket delivery with Keep-Alive fallback, self-healing keepalives, and closed-loop ABR
`CameraSessionDriver` SHALL decouple helper `camstream` pipe draining from network transmission using a 1-slot latest-frame mailbox so slow network links drop intermediate frames rather than accumulating multi-second pipe latency. When a desktop companion WebSocket session is active, `CompanionSink.send_frame` SHALL transmit sealed `{kind: "media", envelope}` frames directly over the WebSocket and fall back to a persistent `HTTPSConnection` Keep-Alive pool otherwise; inbound WebSocket `{kind: "command", envelope}` messages SHALL be unsealed directly into the command queue without requiring an HTTP `/command` round-trip. `CameraSessionDriver` SHALL auto-recover an inactive session when a `camera.keepalive` arrives carrying `args` while `camera_enabled` is true, and downshift capture dimensions to `480x270` when consecutive frame uploads exceed `1.1s`. `CamStream.frames()` and `CamStream.close()` SHALL NOT raise `ValueError: I/O operation on closed file` on concurrent teardown.

#### Scenario: Slow uplink drops intermediate frames via 1-slot mailbox without pipe backlog
- **WHEN** `camstream` emits frames 1, 2, 3, and 4 while frame 1 is still uploading over a slow link
- **THEN** the sender transmits frame 1 followed immediately by the newest frame 4, skipping stale frames 2 and 3

#### Scenario: Direct WebSocket command and media path bypasses cold HTTP polling
- **WHEN** a paired desktop has an active companion WebSocket and receives a sealed `{kind: "command", envelope}` containing `camera.start`
- **THEN** `CameraSessionDriver` starts immediately without an HTTP `/command` round-trip and streams `{kind: "media", envelope}` frames over the WebSocket

#### Scenario: Concurrent stream close during frame iteration does not raise ValueError
- **WHEN** `CamStream.close()` is invoked from another thread while `CamStream.frames()` is reading helper stdout
- **THEN** `CamStream.frames()` exits cleanly without raising `ValueError: I/O operation on closed file`
