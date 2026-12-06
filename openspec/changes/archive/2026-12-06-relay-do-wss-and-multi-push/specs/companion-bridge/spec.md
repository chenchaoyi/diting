## ADDED Requirements

### Requirement: Relay SHALL provide per-channel Durable Object WebSockets, multi-device APNs with mutable-content, and custom domain routing
The companion relay SHALL expose an authenticated WebSocket endpoint (`GET /v1/channel/:id/ws?role=desktop|mobile`) backed by a per-channel SQLite Durable Object (`ChannelHub`) using Hibernatable WebSockets so newly stored sealed events, commands, and media frames fan out in real time while preserving D1 persistence and HTTP polling fallback. The relay SHALL persist multiple APNs device tokens per channel in `push_devices`, fan out notifications to all active devices, prune stale tokens individually, and emit `mutable-content: 1` (plus `interruption-level: "time-sensitive"` for `insight`/critical alerts and optional `seq` hint) so iOS Notification Service Extensions can decrypt notifications locally. Production routing SHALL serve custom domain `diting-relay.ccy.dev` while retaining `workers_dev` compatibility.

#### Scenario: Stored event fans out over WebSocket and to multiple APNs devices
- **WHEN** two mobile devices register APNs tokens on a channel, a mobile socket connects to `/v1/channel/:id/ws?role=mobile`, and the desktop POSTs a new sealed event
- **THEN** the WebSocket receives the sealed `event` frame immediately and both registered APNs tokens receive a `mutable-content: 1` push payload

#### Scenario: Desktop command loop wakes immediately on WebSocket command notification
- **WHEN** the desktop companion holds a WSS connection to `/v1/channel/:id/ws?role=desktop` and a mobile peer POSTs a sealed command
- **THEN** the Durable Object forwards a `command` frame to the desktop socket so the desktop drains the command immediately instead of waiting for the next poll tick, and gracefully falls back to HTTP polling when WSS is unavailable
