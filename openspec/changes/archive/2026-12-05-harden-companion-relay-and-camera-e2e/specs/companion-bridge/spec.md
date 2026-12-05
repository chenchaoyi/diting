## ADDED Requirements

### Requirement: Companion push privacy SHALL default to opaque content-free doorbells with an opt-in summary toggle
The desktop companion sink SHALL honour `DITING_COMPANION_PUSH_PRIVACY` (`opaque` or `summary`, defaulting to `opaque`). Under `opaque`, the sink SHALL omit cleartext event summaries (`push.body`) and send only the coarse category doorbell (`link`, `ble`, `lan`, `bonjour`, `env`, `insight`) so no SSID, BSSID, IP, or device name transits the relay or APNs in cleartext. Under `summary`, the sink MAY attach a concise localised `push.body` sibling alongside the encrypted envelope.

#### Scenario: Default opaque mode omits cleartext summary
- **WHEN** `DITING_COMPANION_PUSH_PRIVACY` is unset or set to `opaque` and a push-worthy event is offered
- **THEN** the queued relay payload includes only the coarse category and omits `push.body`

#### Scenario: Summary mode attaches localized push body
- **WHEN** `DITING_COMPANION_PUSH_PRIVACY=summary` and a push-worthy event is offered
- **THEN** the queued relay payload includes the localized `push.body` sibling alongside the sealed envelope

### Requirement: Relay client queue SHALL be thread-safe, resilient to poison-pill 4xx envelopes, and delete remote channels on unpair or re-pair
`RelayClient` SHALL serialize queue and failure-counter mutations with a lock. When the relay rejects an envelope with a permanent client error (`400`, `404`, `413`, `422`), `RelayClient.flush()` SHALL drop the poison-pill envelope, increment the dropped counter, and continue draining subsequent envelopes rather than head-of-line blocking the queue; retryable errors (`0`, `401`, `403`, `408`, `429`, `5xx`) SHALL preserve order and retry later. Desktop `unpair` and `re-pair` flows (CLI and TUI) SHALL make a best-effort `DELETE /v1/channel/{id}` request to purge the old channel and its APNs token on the relay before removing or replacing local pairing state.

#### Scenario: Permanent 400 envelope is dropped without blocking later envelopes
- **WHEN** the head envelope returns HTTP `400` and the next envelope returns HTTP `200`
- **THEN** the bad envelope is dropped (`dropped == 1`) and the subsequent valid envelope is delivered

#### Scenario: Unpair issues best-effort relay channel deletion
- **WHEN** the user runs `diting companion unpair` or unpairs from the TUI while paired
- **THEN** desktop sends a best-effort `DELETE /v1/channel/{id}` before clearing local pairing state

### Requirement: Relay SHALL enforce size limits, APNs token validation, idempotent push deduplication, atomic queue drains, and scheduled expiry cleanup
The companion relay SHALL reject oversized JSON bodies with HTTP `413` (64 KiB for event/command/APNs routes, 512 KiB for `/media`), accept `"insight"` as a valid push category, validate APNs device tokens as 64–200 hex characters before storing them, clear stored APNs tokens on APNs `410` or `400 BadDeviceToken`/`DeviceTokenNotForTopic`, skip APNs dispatch when an idempotent `POST` retry inserts zero rows (`meta.changes == 0`), drain `/command` and `/media` queues atomically in a single SQL `DELETE ... RETURNING` statement, and prune expired rows across all tables via a scheduled Cloudflare Cron trigger.

#### Scenario: Oversized payload is rejected with 413
- **WHEN** a client POSTs a body exceeding the route's byte cap
- **THEN** the relay responds with HTTP `413` and stores nothing

#### Scenario: Invalid APNs token is rejected with 400
- **WHEN** a client registers a non-hex or path-traversal APNs token
- **THEN** the relay responds with HTTP `400` and leaves `apns_token` unchanged

#### Scenario: Idempotent event retry does not send a duplicate APNs push
- **WHEN** the same `(channel, seq)` envelope is POSTed twice while an APNs token is registered
- **THEN** only the first insert triggers an APNs push
