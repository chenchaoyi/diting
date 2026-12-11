## ADDED Requirements

### Requirement: Revoked companion channels return 403 on read paths and purge aged APNs fallback tokens
When a channel has been explicitly unpaired and recorded in `revoked_channels`, `GET` read endpoints SHALL return HTTP `403` rather than `404`, and scheduled cleanup SHALL clear `channels.apns_token` whenever its backing `push_devices` row ages out.

#### Scenario: GET on unpaired channel returns 403
- **WHEN** a channel is deleted via `DELETE /v1/channel/:id` and a client subsequently calls `GET /v1/channel/:id`
- **THEN** the relay responds with HTTP `403` (`channel revoked`)
