## ADDED Requirements

### Requirement: Routine discovery and warmup events sync silently without APNs banners
The desktop companion sink SHALL classify routine discovery chatter (`bonjour_service_seen`, `ble_device_seen`, `lan_host_dhcp_rotation`, `roam`, `network_change`), startup warmup arrivals (`at_launch: true`), `low`-salience `lan_host_seen` arrivals, and `lan_host_seen` arrivals occurring during the post-`network_change` warmup window as silent-sync events. Silent-sync events SHALL still be sealed, stored in the relay, and delivered over live WebSockets with `X-Diting-Silent: 1`, but SHALL NOT trigger audible APNs doorbell notifications. Security `insight` events, confidence-gated `rf_stir`, `loss_burst`, `latency_spike`, `link_state`, and post-warmup unfamiliar `lan_host_seen` events SHALL continue to trigger audible APNs notifications.

#### Scenario: Bonjour discovery syncs silently
- **WHEN** a `bonjour_service_seen` event passes `PushPolicy` and is offered to `CompanionSink`
- **THEN** the envelope is sealed and queued with `X-Diting-Silent: 1` and no audible APNs doorbell is fired

#### Scenario: At-launch and post-network-change LAN arrivals sync silently
- **WHEN** a `lan_host_seen` event arrives with `at_launch: true` or within 30 seconds after a `network_change` event
- **THEN** the envelope is queued as silent sync (`X-Diting-Silent: 1`) rather than firing an audible APNs banner

#### Scenario: Security insight remains audible
- **WHEN** a `warn` or `critical` `insight` event is offered to `CompanionSink`
- **THEN** it is queued as an audible push with category `insight` and without `X-Diting-Silent: 1`

### Requirement: Relay supports APNs collapse IDs and bounded pull limits
The companion relay SHALL attach an `apns-collapse-id` header scoped to the coarse category (`diting-<category>`) on non-`insight` APNs pushes so rapid bursts coalesce on the lock screen, while omitting `apns-collapse-id` on `insight` pushes so distinct security alerts remain individually visible. The relay's `GET /v1/channel/:id` pull endpoint SHALL accept an optional `?limit=<N>` query parameter clamped to `[1, MAX_PULL]` so memory-constrained clients such as iOS Notification Service Extensions can fetch a bounded envelope slice.

#### Scenario: Non-insight push carries category collapse ID
- **WHEN** the relay dispatches an APNs push for category `link`
- **THEN** the APNs HTTP request includes header `apns-collapse-id: diting-link`

#### Scenario: Insight push does not collapse distinct alerts
- **WHEN** the relay dispatches an APNs push for category `insight`
- **THEN** the APNs HTTP request omits `apns-collapse-id`

#### Scenario: Pull endpoint honours bounded limit query parameter
- **WHEN** a client requests `GET /v1/channel/:id?since=0&limit=2` against a channel with 5 envelopes
- **THEN** the relay returns only the first 2 envelopes in ascending sequence order with `cursor` equal to the 2nd sequence number
