# Design: Companion push noise control & APNs collapse/limit

## Silent vs Audible Forwarding
- `PushPolicy` retains `should_push(payload, now) -> bool` for backward compatibility and adds `is_silent(payload, now) -> bool` (driven by a unified decision helper).
- `SILENT_SYNC_TYPES = frozenset({"bonjour_service_seen", "ble_device_seen", "lan_host_dhcp_rotation", "roam", "network_change"})`.
- Any event with `payload.get("at_launch") is True` is always classified as silent sync.
- When `network_change` is observed at `now`, `PushPolicy` sets `_network_warmup_until = now + warmup_s` (default `30.0` seconds); `lan_host_seen` arrivals before `_network_warmup_until` are classified as silent sync so joining a busy Wi-Fi network does not trigger a burst of lock-screen banners.
- When `lan_host_seen` carries `salience == "low"` (e.g., an occasional known host), it is classified as silent sync; `notable`/`high` (first-time / returning) or unscored (`salience` absent) remain audible outside warmup.
- `CompanionSink.offer()` passes `silent=self._policy.is_silent(payload, now)` to `_enqueue_payload()`, which sets `X-Diting-Silent: 1` (and `push.silent = True` when absent) so the relay broadcasts over WSS and stores the envelope in D1 while skipping APNs.

## Relay APNs Collapse & Pull Limit
- `sendPush(env, deviceToken, sandbox, payload, opts = {})` attaches `apns-collapse-id` header when `opts.collapseId` is a non-empty string.
- In `handleStore`, non-`insight` pushes pass `collapseId: category ? "diting-" + category : "diting-activity"`. `insight` pushes omit `collapseId` so distinct security threats are never overwritten by one another.
- In `handlePull`, parse optional `?limit=` query parameter: if a positive integer, clamp to `Math.min(Math.max(parsed, 1), maxPull)`, otherwise default to `maxPull`.
