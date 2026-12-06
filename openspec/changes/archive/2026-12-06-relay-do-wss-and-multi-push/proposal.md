# Change: Relay Durable Objects WSS, Multi-Device Push, Custom Domain & Desktop Wake Client (Phase 4A)

## Why

The companion relay currently relies on D1 HTTP polling for events, commands, presence, and live camera frames, stores only a single APNs device token per channel on `channels.apns_token`, and defaults to `*.workers.dev`. Adding a per-channel Durable Object WebSocket hub (`ChannelHub`), a dedicated `push_devices` table with `mutable-content: 1` APNs payloads (preparing iOS NSE lock-screen decryption), and custom domain `diting-relay.ccy.dev` delivers sub-200ms real-time fanout and multi-phone push while staying 100% backward-compatible with v3 keys and HTTP polling fallback.

## What Changes

1. **Relay Durable Object + WebSocket hub (`relay/src/channel_hub.js`, `relay/src/index.js`, `relay/wrangler.jsonc`)**:
   - Add SQLite-backed `ChannelHub` Durable Object using the Hibernatable WebSockets API, routed deterministically per channel (`idFromName(channelId)`).
   - Expose authenticated `GET /v1/channel/:id/ws?role=desktop|mobile` (`Upgrade: websocket`).
   - Broadcast sealed `event`, `command`, and `media` envelopes from HTTP stores directly to connected peer sockets, count connected mobile sockets in `/presence`, and close sockets on `DELETE /v1/channel/:id`.
   - Bind custom domain `diting-relay.ccy.dev` (`custom_domain: true`) while preserving `workers_dev: true` and enabling Workers observability logs/traces.
2. **Multi-device APNs & NSE-ready payloads (`relay/migrations/0004_push_devices.sql`, `relay/src/apns.js`, `relay/src/index.js`)**:
   - Add `push_devices(channel, token, sandbox, updated)` table and migrate existing `channels.apns_token` entries.
   - Fan out APNs pushes to all registered devices on a channel and prune stale (`410` / `BadDeviceToken` / `Unregistered` / `DeviceTokenNotForTopic`) tokens cleanly.
   - Include `"mutable-content": 1`, `"interruption-level": "time-sensitive"` for `insight`/critical pushes, and optional `seq` hint in APNs userInfo.
3. **Desktop default relay domain & stdlib WSS wake client (`src/diting/companion/__init__.py`, `src/diting/companion/ws_client.py`, `src/diting/companion/runtime.py`)**:
   - Update `DEFAULT_RELAY_URL` to `https://diting-relay.ccy.dev`.
   - Add a zero-dependency asyncio RFC 6455 WebSocket wake client (`ws_client.py`) so `command_poll_loop` wakes immediately on incoming `command` frames over WSS and falls back seamlessly to HTTP polling whenever WSS is unavailable.

## Impact

- Affected specs: `companion-bridge`
- Affected code: `relay/`, `src/diting/companion/`, `tests/`
- Backward compatibility: Existing v3 pairings on `*.workers.dev` and HTTP polling clients remain fully supported with zero forced re-pairing.
