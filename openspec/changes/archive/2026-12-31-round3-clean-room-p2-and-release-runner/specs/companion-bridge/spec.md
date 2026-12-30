## ADDED Requirements

### Requirement: Standalone TUI Desktop Status Forwards Live Gateway and WAN RTT

When `DitingApp` owns companion forwarding (`_daemon_active == False`), `_maybe_offer_tui_desktop_status` SHALL populate `gateway_rtt_ms` and `wan_rtt_ms` from `LatencyAggregate.rtt_ms`.

#### Scenario: Populated LatencyAggregate forwards RTT in standalone TUI mode

- **WHEN** `DitingApp` runs paired without an active `diting daemon` and `_latency_gw_agg` / `_latency_wan_agg` hold non-null `rtt_ms` values
- **THEN** the emitted `desktop_status` payload carries those numeric `gateway_rtt_ms` and `wan_rtt_ms` values rather than `None`
