# Tasks

- [x] Add `wait_timeout` drain synchronization to `WsSessionBridge.send_json` and `_outbound_pump` in `src/diting/companion/ws_client.py`.
- [x] Add bounded `cmd_id` deduplication, `ws_only` command draining, `poll_http_commands()`, and `seq <= 2` background `/media` seeding in `src/diting/companion/sink.py`.
- [x] Thread `ws_only` through `CameraSessionDriver.tick` and decouple `_http_fallback_loop` inside `command_poll_loop` in `src/diting/companion/camera.py` and `src/diting/companion/runtime.py`.
- [x] Update `tests/TESTING.md`, `docs/zh/TESTING.md`, and `tests/test_video_wss_abr_and_weekly_calibration.py` with regression guards for stalled-HTTP WS fast-path dispatch, dual-send `cmd_id` deduplication, and WS drain backpressure.
