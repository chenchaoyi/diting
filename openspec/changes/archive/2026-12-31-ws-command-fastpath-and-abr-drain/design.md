# Design: Non-Blocking WS Command Fast-Path, `cmd_id` Deduplication & WS Drain Backpressure

## Architecture

1. **Decoupled HTTP Command Fallback Loop (`runtime.py`, `sink.py`, `camera.py`)**:
   - `CompanionSink.drain_commands(*, ws_only: bool = False)` skips HTTP polling when `ws_only=True`.
   - `CompanionSink.poll_http_commands()` runs HTTP `client.poll_commands()` outside `self._lock`, unseals and deduplicates envelopes into `self._ws_commands`, and returns the count of newly accepted commands.
   - When `can_ws` is active in `command_poll_loop`, a dedicated `_http_fallback_loop` coroutine polls `poll_http_commands()` (every `8.0s` while WS is connected, `1.2s` while WS is disconnected) and signals `wake_event` when commands arrive, while the main loop calls `driver.tick(ws_only=True)` immediately on `wake_event`.
2. **Class-Wide `cmd_id` Deduplication (`sink.py`)**:
   - `CompanionSink` maintains a bounded `deque(maxlen=128)` of recently accepted `cmd_id` strings (`_seen_cmd_ids`) under `self._lock`. Both `ingest_ws_command` and HTTP `/command` drains check `_accept_command_unlocked(cmd)` so dual-sent WSS + HTTP commands execute at most once across all v3/v4 command types.
3. **Synchronous WS Drain Backpressure & Initial D1 `/media` Seeding (`ws_client.py`, `sink.py`)**:
   - `WsSessionBridge.send_json(..., wait_timeout=5.0)` attaches a `threading.Event` completed by `_outbound_pump` after `await _send_raw_frame(...)` (or cleared on socket detach/error).
   - `CompanionSink.send_frame` awaits actual WebSocket drain completion (falling back to `client.post_media` if WS stalls/disconnects) so `CameraSessionDriver` measures true network upload latency for 1-slot frame dropping and closed-loop ABR (`480x270`), and asynchronously seeds `client.post_media` for `seq <= 2` on real network transports so HTTP-polling viewers receive immediate first frames while their WSS handshake completes.
