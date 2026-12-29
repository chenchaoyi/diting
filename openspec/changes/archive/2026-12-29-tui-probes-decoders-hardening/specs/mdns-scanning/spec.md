## ADDED Requirements

### Requirement: Active mDNS keepalive probes SHALL refresh all tracked services without starving services beyond the concurrency cap
`BonjourPoller._maybe_kick_active_probes()` SHALL select up to 32 services ordered by oldest `last_seen` first (or round-robin rotation) so busy LANs with more than 32 Bonjour services refresh every entry across cycles rather than repeatedly probing only the first 32.

#### Scenario: Busy LAN with >32 Bonjour services probes oldest entries first
- **WHEN** `_state` holds 40 services where services #33..#40 have older `last_seen` timestamps than #1..#32
- **THEN** `_maybe_kick_active_probes()` schedules probes for the oldest entries first rather than always picking the first 32 insertion-order keys
