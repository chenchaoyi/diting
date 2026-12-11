## ADDED Requirements

### Requirement: Active-probe LAN sweeps overlap multicast discovery and bound reverse-DNS work
When active discovery is armed on `LANInventoryPoller`, the poller SHALL launch multicast SSDP M-SEARCH and mDNS meta-queries concurrently with the ICMP ping sweep rather than serially afterwards, SHALL keep reverse-DNS lookups bounded independently of ping concurrency while skipping hosts already carrying a Bonjour name or cached hostname for the same IP, and SHALL offload blocking `ifconfig`, `arp`, and OUI-table reads off the asyncio event loop.

#### Scenario: SSDP overlaps with ICMP sweep and named hosts skip reverse DNS
- **WHEN** `LANInventoryPoller` executes an active-probe sweep containing a host already named via Bonjour
- **THEN** SSDP M-SEARCH begins before the ICMP ping sweep finishes and reverse DNS is only queried for unnamed hosts
