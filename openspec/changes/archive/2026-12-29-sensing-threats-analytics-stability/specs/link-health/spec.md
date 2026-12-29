## ADDED Requirements

### Requirement: LatencyPoller SHALL offload DNS resolution off the event loop and clear WAN history on IP change
`LatencyPoller._probe_loop()` SHALL offload periodic DNS resolution via `run_daemon()`, compute `wan_skipped_reason` from that single resolution pass, and clear `_history["wan"]` whenever the resolved WAN IP changes.

#### Scenario: WAN IP change resets WAN latency history
- **WHEN** `LatencyPoller` resolves a new WAN target IP on refresh
- **THEN** prior RTT samples from the previous WAN IP are cleared from `_history["wan"]`
