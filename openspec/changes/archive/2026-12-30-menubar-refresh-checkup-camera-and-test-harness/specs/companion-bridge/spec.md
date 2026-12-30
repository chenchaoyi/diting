## ADDED Requirements

### Requirement: Companion client and WebSocket teardown SHALL preserve channel identity and enforce bounded close timeouts
`RelayClient` and `CompanionSink` SHALL expose the active `channel` identifier via a public `.channel` property so headless and daemon runtimes never mistake an already-paired sink for `None` on startup. `ws_client.run_ws_session` SHALL bound `StreamWriter.wait_closed()` with a finite timeout (`<= 2.0 s`), and `command_poll_loop` / `CaptureEngine.reconcile_companion` SHALL bound task cancellation awaits so a half-open TLS socket cannot deadlock status publishing or stop `CameraSessionDriver` from polling remote camera and control commands. `_helper.CamStream.frames()` SHALL exit cleanly without raising when `CamStream.close()` closes the underlying pipe on session stop.

#### Scenario: Paired daemon boot does not trigger spurious companion teardown or hang on slow TLS close
- **WHEN** `diting daemon` starts with an existing `diting-companion.json` pairing and a WebSocket stream whose `wait_closed()` blocks indefinitely
- **THEN** `CaptureEngine._companion_channel` matches the paired channel at startup without spurious teardown, and explicit reconciliation / shutdown completes within 2.5 seconds without blocking `_status_publisher` or `CameraSessionDriver`
