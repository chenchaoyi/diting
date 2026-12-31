# Design: Full-Duplex WSS + ABR Video Pipeline, Priority Relay Queue & 7-Day Health Calibration

## 1. Full-Duplex WebSocket + Keep-Alive HTTP Transport

- **`KeepAliveHttpPool` (`src/diting/companion/relay_client.py`)**:
  - Maintains a thread-safe pool of `http.client.HTTPSConnection` / `HTTPConnection` instances keyed by `(scheme, host, port)` sharing one module-level `ssl.create_default_context()` so PEM CA roots are parsed once per process instead of once per HTTP request.
  - Each request checks out an idle connection (or opens a new one when concurrent threads need parallel sockets, e.g. media pump + event flush), sends `Connection: keep-alive`, reads the response body completely so the socket is reusable, and retries once transparently on stale keep-alive EOF (`RemoteDisconnected`, `BrokenPipeError`, `ConnectionResetError`).
- **Two-Lane Priority Queue in `RelayClient`**:
  - `_high_queue`: `command_ack`, `desktop_status`, `lan_snapshot`, `checkup_result`, `insight`, `link_state`, `network_change`. Superseded `desktop_status` and `lan_snapshot` envelopes in `_high_queue` are replaced/coalesced before send so stale snapshots never pile up.
  - `_bulk_queue` (bounded at `256`): `ble_device_seen`, `bonjour_service_seen`, `rf_stir`, `roam`, `lan_host_seen`, `lan_host_dhcp_rotation`, `latency_spike`, `loss_burst`.
  - `_flush_locked` always drains `_high_queue` completely before `_bulk_queue`, and `flush_loop` bounds each periodic tick with `deadline_s=4.0`.
  - In `PushPolicy`, `ble_device_seen` with `salience == "low"` and no decoded tracker/name identity is kept local rather than forwarded silently to the cloud relay, preventing dense-office BLE churn from saturating cross-border bandwidth.
- **Bidirectional `CompanionWsHandle` (`src/diting/companion/ws_client.py` + `sink.py` + `runtime.py`)**:
  - `ws_wake_loop` accepts an optional `WsOutboundBridge` exposing thread-safe `send_json(obj) -> bool` (backed by an `asyncio.Queue(maxsize=4)` drained by a writer coroutine on the active WebSocket; media frames replace stale unsent media items in the 4-slot queue).
  - When `{kind: "command", "envelope": env}` arrives on the desktop WebSocket, `sink.ingest_ws_command(env)` opens and queues the plaintext command in memory and sets `wake_event`; `sink.drain_commands()` returns any in-memory WS commands immediately (only polling HTTP `/command` when no WS commands arrived or periodically as a safety net), while `CameraSessionDriver._seen_ids` deduplicates `cmd_id` across WS and HTTP.
  - `CompanionSink.send_frame(frame)` seals the media envelope and sends `{kind: "media", "envelope": env}` over the live `WsOutboundBridge` when connected (returning `200`), falling back to `RelayClient.post_media(env)` (over Keep-Alive HTTP) when the WebSocket is disconnected.

## 2. Decoupled 1-Slot Latest-Frame Camera Pump + Fast First Frame + ABR

- **`CamStream` Safe Line Reader (`src/diting/_helper.py`)**:
  - Replaces `for line in stdout:` (which raises `ValueError: I/O operation on closed file` when `close()` terminates the helper while `TextIOWrapper` holds internal buffer state) with an explicit `while not self._closed: line = stdout.readline()` guarded by `(ValueError, OSError)` when `self._closed` is true, and captures stderr via a non-blocking pipe/temp reader on unexpected exit for accurate TCC / missing-camera error classification.
- **Fast First Frame (`helper/Sources/diting-tianer/CameraCommands.swift`)**:
  - Uses a `0.20s` warmup before Frame #1 (`kCamStreamFirstWarmup = 0.20`) and caps Frame #1 downscale to `min(wantW ?? 640, 640) x min(wantH ?? 360, 360)` at `min(quality, 0.45)` (~8–14 KB JPEG) so the viewer lights up in `< 1s`, then streams subsequent frames at requested `(wantW, wantH, quality)`.
- **1-Slot Latest-Frame Mailbox & Closed-Loop ABR (`src/diting/companion/camera.py`)**:
  - `_run_pump` spawns a lightweight pipe-reader helper thread that continuously drains `stream.frames()` into a single `latest_frame` slot protected by `threading.Condition`. The network sender always picks up the **newest** captured frame, dropping intermediate frames whenever network RTT exceeds capture interval (zero latency accumulation), while keeping `command_ack` strictly NACK-only for fast-fail rejections.
  - Self-healing keepalive: if `camera.keepalive` arrives with `args` while `not self._active` and `camera_allowed()` is true, `_handle_locked` starts the session automatically.
  - Closed-loop ABR: if 2 consecutive `send_frame` calls take `> 1.1s` while `active_width > 480`, the pump marks an ABR downshift to `(width=480, height=270, quality=0.38, interval_s=max(interval_s, 0.5))` and hot-swaps `camstream` cleanly without tearing down the session.

## 3. 7-Day Stability Score, CoPP Attribution & Familiarity Hygiene

- **CoPP Tolerance (`src/diting/outage_log.py`)**:
  - Widen `WAN_HEALTHY_WINDOW_S` from `5.0s` to `8.0s` and consider WAN healthy whenever `self._consec_losses.get("wan", 0) < self._loss_threshold and "wan" not in self._active` so a single dropped WAN ping does not disable gateway ICMP CoPP suppression.
- **Weekly Report Calibration (`src/diting/weekly_report.py`)**:
  - Separate isolated `< 30s` `target == "router"` `cause == "loss_burst"` intervals that have **no overlapping `wan` or `wifi` outage** within `±15s` as control-plane CoPP blips rather than data-plane outages.
  - Compute `overall = summarize_outages(effective_outages, days=monitored_window_s / 86400.0, now=ref_utc)` so `uptime_pct` and `score` share the identical monitored-span denominator.
  - When `len(daily_scores) >= 2`, compute the multi-day score as the monitored-duration-weighted mean of monitored daily scores (clamped so overall `score >= min(daily_scores)`), eliminating the cross-day penalty-stacking paradox where `[59, 81]` scored `40 F`.
- **Rotating BLE & Self/Gateway Trust Hygiene (`src/diting/familiarity.py`, `lan_bridge.py`, `weekly_report.py`)**:
  - Exclude rotating manufacturer payloads (`0x004C` Apple, `0x0006` Microsoft CDP, `0x0075` Samsung Continuity) and all-zero manufacturer payloads from raw `ble:<manufacturer_hex>` per-device keys.
  - Strip `vn:<vid>/` and `sd:` prefixes for display in `weekly_report`, filter all-zero and legacy `06000109...` rotating hex keys plus the Mac's own hostname, and default `is_self` / `is_gateway` LAN hosts to `trust_state = "confirmed"` (unless marked `suspicious`).
