# Proposal: Full-Duplex WSS + ABR Remote Video Pipeline, Priority Relay Queues, Self-Identity Trust & 7-Day Health Calibration

## Why

Live production diagnostics on an enterprise Wi-Fi office Mac (`Meituan`, 232 active BLE beacons, ~120 Kbps cross-border throughput to `diting-relay.ccy.dev`) exposed three interlocking defects:

1. **Zero-frame remote camera streaming**:
   - `RelayClient` opened a brand-new cold TCP + TLS 1.3 handshake + full PEM CA bundle parse (`urllib.request.urlopen(timeout=10)`) on every frame, command poll, and event. Uploading `1280x720` (~150 KB base64) frames over cross-border HTTP exceeded the 10 s timeout on every frame.
   - Although Cloudflare `ChannelHub` already relays `{kind: "command"}` and `{kind: "media"}` in memory over persistent WebSockets, desktop `ws_client.py` discarded incoming command envelopes and `CompanionSink.send_frame` never sent media over WebSocket.
   - `CameraSessionDriver._run_pump` coupled capture pipe reading and network uploading on one blocking thread (causing multi-second pipe lag and `ValueError: I/O operation on closed file` on teardown in `CamStream.frames()`), ignored `camera.keepalive` recovery when inactive, and waited `0.7s` before emitting an oversized first frame.
   - High-volume rotating office BLE sightings (`ble_device_seen`) flooded a single 1,000-item FIFO queue (`seq 4088` on disk vs `seq 3119` on relay — 30 minutes behind), starving `command_ack`, `desktop_status`, and `lan_snapshot`.
2. **Paradoxical `40/100 F` 7-day stability score despite `99.89%` uptime and `[59, 81]` daily scores**:
   - `build_weekly_report` divided `uptime_pct` by `7.0` days while compressing penalties from two partial calendar days into a `1.0`-day `monitored_window_s`, yielding an overall score 19 points lower than the worst monitored day (`59`).
   - Isolated `<30s` gateway ICMP `loss_burst` records with zero overlapping `wan` or `wifi` outages (enterprise router ICMP CoPP drops while WAN forwarding stayed up) were scored as full network outages, and `OutageTracker.is_wan_healthy` disabled CoPP suppression on a single WAN packet jitter sample (`_consec_losses["wan"] == 1 < loss_threshold`).
3. **Rotating BLE beacon explosion & self/gateway trust gaps**:
   - `familiarity_key("ble", ...)` keyed raw rotating Microsoft CDP (`0x0006`, `0600010920...`), Samsung Continuity (`0x0075`), and all-zero payloads as unique physical devices (`+3,432 new BLE` in 24h), and `weekly_report` surfaced raw `vn:None/...` prefixes, all-zero hex strings, and the Mac's own hostname in `top_unconfirmed`.
   - `build_lan_snapshot_payload` did not stamp default `"trust_state": "confirmed"` on `is_self` and `is_gateway` hosts.

## What Changes

- **Full-duplex WSS command/media data plane + persistent HTTP/1.1 Keep-Alive pool**:
  - Upgrade `ws_client.py` with a thread-safe outbound sender (`WsSessionHandle`) and pass inbound `{kind: "command", envelope}` directly to `CompanionSink` -> `CameraSessionDriver` in memory (~300 ms, zero HTTP round-trip), keeping `/command` HTTP polling as deduplicated fallback.
  - Send `{kind: "media", envelope}` directly over the live desktop WebSocket when connected, falling back to a thread-safe per-origin `HTTPSConnection` Keep-Alive pool sharing a cached `ssl.SSLContext`.
- **Two-lane priority relay queue & BLE churn gating**:
  - Prioritize control & state envelopes (`command_ack`, `desktop_status`, `lan_snapshot`, `checkup_result`, `insight`, `link_state`, `network_change`) ahead of bulk discovery, coalesce superseded queued `desktop_status`/`lan_snapshot` payloads in place, bound periodic `flush_loop` slices with `deadline_s=4.0`, and filter low-salience anonymous `ble_device_seen` churn from cloud relay forwarding.
- **1-slot latest-frame mailbox, fast first frame, closed-loop ABR & `CamStream` teardown safety**:
  - Decouple `camstream` pipe draining from network sending via a 1-slot latest-frame mailbox (zero stale frame lag) and make `CamStream.frames()` / `close()` immune to `ValueError: I/O operation on closed file` while retaining stderr diagnostics.
  - Emit a fast lightweight first frame (`0.2s` warmup, `<=640x360 @ q<=0.45`) in `CameraCommands.swift`, self-heal inactive sessions on `camera.keepalive` carrying `args`, and downshift `camstream` to `(480, 270, q=0.38)` automatically when consecutive frame uploads exceed `1.1s`.
- **7-day score convexity, CoPP filtering, BLE identity normalization & self/gateway auto-confirmation**:
  - Tolerate sub-threshold WAN single-ping jitter (`_consec_losses["wan"] < loss_threshold`, `8.0s` window) in `OutageTracker.is_wan_healthy`, exclude isolated `<30s` router ICMP CoPP blips (with zero overlapping WAN/Wi-Fi outage) from weekly outage penalties, align `uptime_pct` and `score` onto the same monitored span, and bound multi-day scores coherently with monitored `daily_scores`.
  - Exclude rotating Microsoft (`0x0006`), Samsung (`0x0075`), and all-zero BLE manufacturer payloads from raw `ble:<hex>` keying, strip `vn:<vid>/` prefixes and self-hostnames in `weekly_report`, auto-confirm `is_self` and `is_gateway` LAN hosts plus bonded macOS `is_connected` BLE peripherals (unless explicitly `suspicious`), ensure Menu Bar upgrade paths wait for `menubar.lock` release before relaunch, and update Menu Bar QR pairing instructions for `diting-mobile` v0.9+.

## Surfaces

- **CLI**: `diting report` and `diting outages` reflect calibrated multi-day scores, aligned monitored-span uptime, cleaned BLE newcomer/lingering labels, and self/gateway confirmation.
- **TUI**: Weekly report modal, LAN self/gateway trust state, and companion subtitle queue health benefit from the priority relay queue, keep-alive pool, and full-duplex WSS camera driver.
- **Daemon**: Eliminates `urllib.urlopen` cold-TLS starvation, 969-envelope BLE queue head-of-line blocking, and `CamStream` closed-file tracebacks; streams camera frames over persistent WSS with ABR.
- **Menu Bar**: Displays calibrated 7-day stability grade/score and clean lingering device names; updates QR pairing instructions to match `diting-mobile` v0.9+ `Listening Posts` flow; `diting-app camstream` emits fast compact first frames.
- **Relay**: Unchanged wire contract (`ChannelHub` already relays `command` and `media` envelopes over WSS and `/command` + `/media` HTTP routes remain intact).
- **Mobile**: Paired with sibling `diting-mobile` update adding outbound WSS command send, compact presets, stream-restart sequence tolerance, and `is_self` / paired-Mac trust classification (`companion-protocol` v4 schema unchanged).
