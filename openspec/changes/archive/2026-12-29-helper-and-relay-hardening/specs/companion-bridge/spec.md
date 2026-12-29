## ADDED Requirements

### Requirement: Relay SHALL enforce atomic revocation, streaming body limits, bounded push devices, and safe WebSocket lifecycle
The companion relay SHALL prevent revoked-channel resurrection via an atomic `INSERT ... WHERE NOT EXISTS (SELECT 1 FROM revoked_channels ...)` in `authorizeOrBind()`, reject revoked channels in `authorizeExisting()` and `ChannelHub` (persisting `"revoked"` in DO storage during `closeAll()`), and batch `handleUnpair()` deletions alongside the revocation tombstone. `readJsonWithLimit()` SHALL stream request body chunks and abort immediately with `413` upon exceeding `maxBytes` without buffering unbounded payloads. `push_devices` SHALL lowercase-normalize tokens and cap stored devices to at most 16 per channel. `ChannelHub.webSocketClose()` SHALL sanitize close codes to RFC 6455 valid values (`1000` or `3000-4999`). Envelope `seq` and pull cursors SHALL require `Number.isSafeInteger`; `handleStore()` SHALL overwrite expired `(channel, seq)` rows on conflict; `buildPushPayload()` SHALL truncate by Unicode code points; `bearer()` SHALL reject whitespace-only tokens; `route()` SHALL cap `channelId` length to 128 characters; and D1 migrations SHALL index `presence(last_seen)`, `push_devices(updated)`, and `envelopes(channel, expiry)`.

#### Scenario: Revoked channel cannot be resurrected by late writes or WS upgrades
- **WHEN** a channel is unpaired via `DELETE /v1/channel/<id>`
- **THEN** subsequent `POST`, `GET`, and `WS` upgrade attempts return `403` and `ChannelHub` rejects upgrades/messages on the revoked hub

#### Scenario: Streaming body cap rejects oversized chunked payloads without buffering
- **WHEN** a chunked request without `Content-Length` streams more than `maxBytes`
- **THEN** `readJsonWithLimit()` cancels the reader and returns `413`

#### Scenario: Push devices are lowercased and capped per channel
- **WHEN** more than 16 APNs tokens (or mixed-case duplicates) are registered for one channel
- **THEN** case-duplicate tokens collapse to one lowercase row and at most 16 devices are retained
