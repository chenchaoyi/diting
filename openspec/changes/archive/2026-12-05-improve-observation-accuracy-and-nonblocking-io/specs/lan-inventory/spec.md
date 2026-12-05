## ADDED Requirements

### Requirement: LAN sweeps SHALL preserve NBNS/UPnP enrichments and restrict Microsoft gaming classification to Xbox signals
`LANInventoryPoller._merge_arp_into_state()` SHALL retain previously discovered `nbns_name`, `upnp_server`, `upnp_friendly_name`, and `upnp_model` fields on existing hosts across periodic ARP sweeps. `lan_classify` SHALL NOT classify generic `Microsoft Corporation` OUI hosts (e.g. Surface laptops/PCs) as `gaming` unless hostname, NBNS, or UPnP signals explicitly identify an Xbox console.

#### Scenario: Periodic ARP sweep retains NBNS and UPnP names
- **WHEN** a host has `nbns_name` and `upnp_friendly_name` populated from an active probe and a subsequent ARP sweep runs
- **THEN** both fields remain intact on the updated `LANHost`

#### Scenario: Microsoft Surface is not misclassified as gaming
- **WHEN** a host has IEEE vendor `"Microsoft Corporation"` and no Xbox indicators
- **THEN** `classify_device` does not return `"gaming"`
