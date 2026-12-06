# Change: Companion push noise control & APNs collapse/limit

## Why
On real iPhone hardware with Notification Service Extension (NSE) enabled, routine discovery chatter (`bonjour_service_seen`, `ble_device_seen`, `lan_host_dhcp_rotation`, `roam`, `network_change`) and startup/network-switch bursts flood the lock screen with dozens of audible APNs banners. In addition, the relay's APNs requests lack `apns-collapse-id` (so repeated category bursts stack instead of collapsing) and `GET /v1/channel/:id` lacks a caller-specified `limit` parameter (forcing NSE to pull up to 500 envelopes against iOS's strict 24 MB extension memory cap).

## What Changes
- **Desktop push policy (`src/diting/companion/push_policy.py`, `src/diting/companion/sink.py`)**:
  - Separate forwarded events into **audible alerts** (`insight`, confidence-gated `rf_stir`, `loss_burst`, `latency_spike`, `link_state`, and post-warmup notable/unscored `lan_host_seen`) vs **silent sync** (`bonjour_service_seen`, `ble_device_seen`, `lan_host_dhcp_rotation`, `roam`, `network_change`, `at_launch` arrivals, `low`-salience `lan_host_seen`, and `lan_host_seen` arriving during a 30s warmup window after `network_change`).
  - Silent sync events still seal and deliver over the relay/WSS timeline (`X-Diting-Silent: 1`), so the mobile Events Drawer stays complete without buzzing the lock screen.
- **Relay APNs collapse & pull limit (`relay/src/apns.js`, `relay/src/index.js`)**:
  - Set `apns-collapse-id` (`diting-<category>`) on non-insight APNs requests so category bursts replace cleanly instead of stacking; omit collapse ID for `insight` so distinct security alerts remain individually visible.
  - Accept optional `?limit=<N>` (clamped to `[1, MAX_PULL]`) on `GET /v1/channel/:id` so iOS NSE can request a bounded slice (`limit=20`).

## Impact
- Affected specs: `companion-bridge`
- Affected code: `src/diting/companion/push_policy.py`, `src/diting/companion/sink.py`, `relay/src/apns.js`, `relay/src/index.js`
- Affected tests: `tests/test_companion_sender.py`, `relay/test/relay.test.js`
