# Proposal: Decouple WebSocket Command Fast-Path from HTTP Poll Stall, Deduplicate Dual-Sent `cmd_id`, and Measure Real WS Media Drain Time

## Why

Live cross-border production testing against `wss://diting-relay.ccy.dev` revealed three subtle head-of-line and backpressure defects:
1. `command_poll_loop` invoked `driver.tick()` -> `sink.drain_commands()`, which ran a synchronous HTTP `GET /command` fallback every 2.5s on the **same** coroutine that dispatches inbound WebSocket commands. When an idle cross-border HTTP Keep-Alive poll stalled for 10–14s, inbound WebSocket `camera.start` commands sat queued behind the stalled HTTP GET, inflating first-frame latency to `15.0s`.
2. Because `diting-mobile` dual-sends control commands over both WSS and HTTP `/command` with the same `cmd_id` for loss resilience, `CompanionSink` could deliver both copies (`2.5s` apart), risking duplicate `checkup.run` / `lan.port_scan` execution or resetting ABR-downshifted camera streams.
3. `WsSessionBridge.send_json` returned `True` immediately upon enqueuing into its in-memory outbox without awaiting socket `writer.drain()`, hiding multi-second cross-border TLS upload congestion from `CameraSessionDriver`'s 1-slot mailbox and closed-loop ABR (`dt_s >= 1.1s`), and leaving D1 `/media` unseeded for mobile clients whose WSS handshake is still completing.

## What Changes

- Decouple periodic HTTP `/command` fallback polling into an independent background coroutine in `command_poll_loop` when WebSocket transport is active, so `driver.tick(ws_only=True)` drains in-memory commands in `<1ms` without ever blocking behind stalled HTTP polls.
- Deduplicate inbound commands by `cmd_id` inside `CompanionSink` across both WebSocket and HTTP `/command` ingestion paths.
- Support synchronous drain-completion waiting (`wait_timeout`) in `WsSessionBridge.send_json` so `CompanionSink.send_frame` measures true WebSocket TLS socket drain latency (feeding closed-loop ABR and 1-slot mailbox backpressure, falling back to HTTP `/media` on stall/disconnect) while seeding D1 `/media` in the background on initial frames (`seq <= 2`).

## Surfaces

- **CLI**: Unchanged.
- **TUI**: Inherits non-blocking WS command dispatch and `cmd_id` deduplication via `companion/runtime.py`.
- **Daemon**: Eliminates the 10–14s cross-border HTTP `/command` head-of-line stall on `camera.start` and remote v4 controls; restores accurate closed-loop ABR over WSS.
- **Menu Bar**: Unchanged.
- **Relay**: Unchanged.
- **Mobile**: Unchanged (seamlessly benefits from sub-2.5s first-frame delivery and `cmd_id` deduplication on dual-sent commands).
