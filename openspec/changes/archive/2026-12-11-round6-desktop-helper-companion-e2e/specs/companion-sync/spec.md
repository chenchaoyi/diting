## ADDED Requirements

### Requirement: Interactive TUI detaches companion timers on unpair or HTTP 403 revocation
When the companion channel is unpaired externally or revoked by the relay (HTTP `403`), `CompanionSink.drain_commands()` and `RelayClient.poll_commands()` SHALL immediately return empty without network I/O, and `DitingApp` SHALL detach the companion sink and stop its flush/camera timers.

#### Scenario: TUI stops companion polling after HTTP 403 revocation
- **WHEN** `RelayClient` marks `auth_rejected = True` after receiving HTTP `403`
- **THEN** `DitingApp` detaches `_companion_sink` on the next tick and stops polling the revoked channel
