# Delta for mdns-scanning

## ADDED Requirements

### Requirement: Bounded concurrent Bonjour resolution and network-change reset
`BonjourPoller` SHALL resolve queued service info requests concurrently under a bounded semaphore so unresponsive services do not stall the snapshot loop, SHALL expose `reset_network()` to clear stale entries when switching networks, and SHALL use layered OUI lookups.

#### Scenario: Network switch clears stale Bonjour state
- **WHEN** `BonjourPoller.reset_network()` is called after switching Wi-Fi networks
- **THEN** entries from the previous network are cleared immediately instead of lingering until TTL expiry
