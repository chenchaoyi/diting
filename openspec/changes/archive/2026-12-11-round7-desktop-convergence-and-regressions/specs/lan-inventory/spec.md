## ADDED Requirements

### Requirement: LAN Inventory Poller SSDP Timeout Forwarding
`LANInventoryPoller` SHALL invoke `lan_probes.probe_ssdp(listen_s=self._ssdp_timeout_s)` whenever a custom SSDP listen window is configured so SSDP/UPnP discovery stays active for short checkup runs.

#### Scenario: Custom SSDP listen duration during room checkup
- **WHEN** `LANInventoryPoller` runs with `ssdp_timeout_s=1.5`
- **THEN** `lan_probes.probe_ssdp` is called with `listen_s=1.5` without raising `TypeError`
