# Delta for lan-inventory

## ADDED Requirements

### Requirement: Dynamic Bonjour resolution, active-discovery name display, and refined host classification
`LANInventoryPoller` SHALL accept a `bonjour_poller_provider` callable resolved per sweep, SHALL enrich the `self` host with Bonjour metadata and `device_class`, and `probe_ssdp()` SHALL prefer `upnp:rootdevice` or responses carrying `LOCATION` over earlier sub-service replies. LAN table and detail views SHALL display `bonjour_name or upnp_friendly_name or nbns_name or hostname`. `lan_classify.classify()` SHALL classify SMB-enabled Macs as `laptop`/`desktop` ahead of `nas`, M-series Mac mini/Studio models as `desktop`, and SHALL NOT classify Anker hardware as `speaker` by OUI alone.

#### Scenario: Windows host with NBNS name renders its NBNS name in the LAN table
- **WHEN** a `LANHost` has `bonjour_name=None`, `hostname=None`, and `nbns_name="WORKSTATION-1"`
- **THEN** `_lan_row_line()` and `LANDetailScreen` display `"WORKSTATION-1"` instead of `—`
