# Delta for analyze

## ADDED Requirements

### Requirement: Per-network aggregation keeps neighbor rf_stir events on the active network
`_PerNetworkAcc` SHALL only override the active connection BSSID from `ev_bssid` on connection, link, and roam events so neighbor-AP `rf_stir` events do not fabricate phantom networks combining the active SSID with a neighbor BSSID.

#### Scenario: Neighbor rf_stir event does not fabricate a phantom network entry
- **WHEN** a log records `link_state(associated, ssid="Home", bssid="aa:aa:aa:00:00:01")` followed by `rf_stir(bssid="bb:bb:bb:00:00:09")`
- **THEN** `aggregate_per_network()` attributes the stir event to `Home (aa:aa:aa:00:00:01)` rather than creating a `Home (bb:bb:bb:00:00:09)` entry
