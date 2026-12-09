# companion-sync Specification

## Purpose

Defines desktop-to-mobile companion sync push hints and APNs priority semantics between `CompanionSink`, `RelayClient`, and the blind Cloudflare Worker relay.

## Requirements

### Requirement: Companion push hints SHALL mark APNs time-sensitive only for critical security threats
`CompanionSink` SHALL set `push.critical = true` only for `insight` events whose `severity` is `"critical"`, and the relay's `buildPushPayload()` SHALL emit `interruption-level: "time-sensitive"` solely when `opts.critical` is truthy so informational insights (`band_steering`, `latency_without_loss`, `camera_session`) deliver as `"active"` without breaking iOS Focus/Sleep modes.

#### Scenario: Critical security insight triggers time-sensitive APNs
- **WHEN** `CompanionSink` forwards an `insight` with `severity: "critical"` (e.g. `evil_twin`)
- **THEN** the relay request includes `push.critical: true` and the APNs payload sets `interruption-level: "time-sensitive"`

#### Scenario: Non-critical insight stays active
- **WHEN** `CompanionSink` forwards an `insight` with `severity: "info"` (e.g. `band_steering`)
- **THEN** `push.critical` is omitted and the APNs payload sets `interruption-level: "active"`
