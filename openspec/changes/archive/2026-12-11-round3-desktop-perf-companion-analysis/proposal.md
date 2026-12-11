# Change: Round 3 Desktop LAN Sweep Performance, Helper, Companion/Relay & Analysis Hardening

## Why

A Round 3 live-environment audit (`checkup --lang zh --duration 6`) and deep code audit across `src/diting/`, `helper/`, and `relay/` uncovered:
1. LAN active-probe sweeps timed out under `--duration 6` because macOS `ping -i 0.2 -W 200` waited ~410 ms per unreachable IP and ran the 3 s SSDP listen serially after the ICMP sweep and rDNS lookups.
2. Swift helper lifecycle and resource-safety gaps in `Disclaim.swift`, `CameraCommands.swift`, `WiFiScan.swift`, `WiFiAssociate.swift`, and `StatusAndNotify.swift`.
3. Companion client/sink/WS/camera/LAN-bridge edge cases and Relay unpair ordering, WS envelope validation, APNs truncation/timeout, and stale `push_devices` pruning gaps.
4. `InsightEngine` re-firing the same single incident after cooldown inside its 10-minute rolling window, `ThreatEngine` accepting blank SSIDs / FIFO-evicting active devices, and `_finalize_daily_trend` unboundedly gap-filling corrupt epoch timestamps.

## What Changes

- **LAN Sweep & Checkup Performance**:
  - Switch macOS ping interval to `-i 0.01`, overlap SSDP M-SEARCH and mDNS meta-query with the ICMP sweep, offload `ifconfig`/`arp`/OUI loading via `run_daemon`, cap rDNS concurrency at 8 while skipping already-named hosts, and scale `ssdp_timeout_s` in `_collect_lan_hosts`.
- **Swift Helper Hardening**:
  - Assign `g_disclaimChildPid` before signal installation and loop `waitpid` on `EINTR`; wrap `CamStreamer.captureOutput` in `autoreleasepool` and bound `requestAccess` wait to 30 s; write inner scan/connection errors to `DITING_*_OUT`; fail fast on password-file staging errors / missing outer output in `WiFiAssociate`; check `getNotificationSettings` before posting in `StatusAndNotify`.
- **Companion & Relay Hardening**:
  - Stop `CameraSessionDriver` immediately on HTTP 401/403 from `send_frame`; catch `http.client.HTTPException` and track `auth_rejected` on `post_media` / `poll_commands`; reset `ws_wake_loop` backoff after stable sessions even on error disconnects; lock & fail-soft `CompanionSink._sync_state_from_disk` and close on external unpair; re-validate channel after `camsnap` in `enable_camera`; prioritize `(is_self, is_gateway, ip)` and include `ssid` in `LanSnapshotThrottle._digest`.
  - In `relay/`: insert `revoked_channels` tombstone before deleting `channels`, return HTTP 400 on malformed percent-encoding, validate WS relayed envelopes and byte limits in `ChannelHub`, truncate APNs `detail` to 256 chars + add 10 s fetch timeout + cancel HTTP 200 response body, and prune stale `push_devices` in `pruneExpired`.
- **Insights, Threats & Analysis**:
  - Require `latest_ts > last` in `InsightEngine._maybe`, bound deques (`maxlen=4096`), and suppress `new_device_cluster` for 30 s after `network_change`; reject blank SSIDs and LRU-refresh `_device_epochs` in `ThreatEngine`; cap `_finalize_daily_trend` gap-fill at 366 days; add `"Apple Continuity"` to `i18n._ZH`.

## Surfaces

- **Desktop (`src/diting/`, `helper/`)**: LAN sweep, checkup, companion runtime/sink/WS/camera/bridge, insights, threats, analysis, Swift helper, tests, `tests/TESTING.md`, `docs/zh/TESTING.md`.
- **Relay (`relay/src/`, `relay/test/`)**: Code & unit tests updated (production deploy requires explicit maintainer confirmation).
- **Mobile (`../diting-mobile`)**: No wire-contract changes.
