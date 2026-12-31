## ADDED Requirements

### Requirement: Dynamic Store Normalizes BSSID Before Redaction Filtering and Resets mDNS Across Network Switches

`read_cached_association()` SHALL normalize `CachedScanRecord` BSSID octets prior to comparing against Apple's redacted `02:00:00:00:00:00` sentinel, `CaptureEngine` SHALL reset `BonjourPoller` state on Wi-Fi network changes, `LANInventoryPoller` SHALL evict stale different-MAC entries when an IPv4 lease moves to a new MAC, and `ThreatEngine` SHALL rank CoreWLAN `"Personal"`, `"Enterprise"`, and `"OWE"` security strings above `"Open"`.

#### Scenario: Unpadded redacted BSSID in CachedScanRecord is filtered out

- **WHEN** `CachedScanRecord` contains unpadded `"2:0:0:0:0:0"` or uppercase `"02:00:00:00:00:00"`
- **THEN** `read_cached_association()` returns `bssid=None` rather than leaking `"02:00:00:00:00:00"`
