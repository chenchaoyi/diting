# Proposal: Harden companion relay, push privacy, and remote-camera E2E lifecycle

## Why

An end-to-end audit across the desktop companion runtime, Cloudflare Worker relay (`relay/`), and `diting-mobile` surfaced five P0/P1 production failures in the companion + remote-camera pipeline:

1. **Bidirectional `seq` collisions & stale frame replay (`X-P0-1`, `X-P1-3`)**: Relay `POST /command` and `POST /media` used `ON CONFLICT(channel, seq) DO NOTHING` without pruning expired rows, and `/media` kept a 600s FIFO backlog. A restarted phone or desktop reusing `seq=1` had commands/frames silently dropped with HTTP `200`, and reopening the viewer replayed minutes-old frames.
2. **Incomplete remote-camera teardown (`X-P0-2`, `X-P1-3`)**: `CameraSessionDriver` lacked thread locking and a public `stop()`, was not stopped on TUI exit/reload/unpair/camera-off or headless `command_poll_loop` cancel, spawned `camstream` without a dedicated process group (`os.killpg`), ignored `camera.start.args`, ignored live `camera_enabled` disk toggles, and did not emit `camera_session` audit events.
3. **Relay hardening & correctness gaps (`W-P0-3`, `X-P1-2`)**: No request body size caps (`413`), unvalidated `deviceToken` interpolated into APNs URLs, no stale APNs token cleanup on `410`/`BadDeviceToken`, missing `"insight"` category in `CATEGORIES`, duplicate APNs push on idempotent `POST` retries (`meta.changes == 0`), non-atomic `SELECT`+`DELETE` in `handleQueueDrain`, and no scheduled Cron cleanup of expired D1 rows.
4. **Desktop `RelayClient` thread safety, poison-pill deadlock & unpair cleanup (`W-P1-4`, `X-P0-4`)**: `_queue` was mutated across event-loop and worker threads without a lock; permanent 4xx envelopes caused head-of-line deadlock; `unpair` and `re-pair` never called `DELETE /v1/channel/:id`, leaving stale APNs tokens active on the relay.
5. **Cleartext APNs push privacy toggle (`D3`, `X-P0-5`)**: Cleartext `push.body` summaries sent SSIDs/BSSIDs/IPs through the relay and APNs unconditionally; users need a default-opaque privacy mode (`DITING_COMPANION_PUSH_PRIVACY=opaque|summary`) until Phase 4 adds iOS NSE local decryption.

## What Changes

- **Relay (`relay/`)**:
  - Enforce body size limits (64 KiB on event/command/APNs routes, 512 KiB on `/media`, returning `413`).
  - Strictly validate APNs `deviceToken` hex format (`/^[0-9a-fA-F]{64,200}$/`) on registration and clear stale tokens on APNs `410` or `400 BadDeviceToken`/`DeviceTokenNotForTopic`.
  - Add `"insight"` to `CATEGORIES`.
  - Only send APNs push when `INSERT ... ON CONFLICT DO NOTHING` actually inserted a new row (`meta.changes > 0`).
  - Make `handleQueueDrain` atomic via `DELETE ... RETURNING`.
  - Switch `/media` to 30s TTL + latest-frame replace semantics, and prune expired rows + replace on conflict in `/command`.
  - Add Cloudflare Cron `scheduled` handler (`0 * * * *`) to prune expired rows across `envelopes`, `commands`, `media`, and `presence`.
- **Desktop Companion (`src/diting/companion/`, `_helper.py`, `tui.py`, `cli.py`, `capture.py`, `insights.py`, `i18n.py`)**:
  - Default `DITING_COMPANION_PUSH_PRIVACY=opaque` (content-free category doorbell; set `summary` to opt into cleartext push summaries).
  - Add `threading.Lock` to `RelayClient`, drop permanent 4xx poison-pill envelopes (`400`/`404`/`413`/`422`) instead of head-of-line blocking, and add `delete_channel()` invoked best-effort on CLI/TUI `unpair` and `re-pair`.
  - Run `camstream` in its own process group (`start_new_session=True`) and terminate/kill the full process group on `CamStream.close()`.
  - Make `CameraSessionDriver` thread-safe with public `stop()`, honour clamped `camera.start.args`, emit `camera_session` start/stop audit events (valid v2/v3 `insight` payloads with no frame bytes), watch live `camera_enabled` disk state, and stop active sessions on all shutdown/reload/disable/unpair paths.
- Update `SECURITY.md`, `README.md`, `docs/zh/README.md`, `tests/TESTING.md`, `docs/zh/TESTING.md`, and add unit/integration tests for every guard.

## Impact

- Relay changes take effect in production only after a separate maintainer-approved `cd relay && npm run migrate:remote && npm run deploy` step.
- Companion wire protocol remains v1/v2/v3 compatible with zero breaking schema changes.
