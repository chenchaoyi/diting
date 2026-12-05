## ADDED Requirements

### Requirement: UPnP LOCATION fetches SHALL reject unsafe URLs, redirects, DTD entities, and unbounded concurrency
`fetch_upnp_location` SHALL validate the `LOCATION` URL before issuing any HTTP request:
- Only `http` and `https` schemes SHALL be permitted (`file://`, `ftp://`, `data://`, etc. SHALL be rejected).
- The host SHALL be a literal RFC 1918 private IPv4 address; hostnames, public IPs, loopback (`127.0.0.0/8`), link-local / cloud metadata (`169.254.0.0/16`), multicast, unspecified (`0.0.0.0`), and embedded URL credentials SHALL be rejected.
- When `expected_ip` (the SSDP reply source IP) is supplied, the `LOCATION` host SHALL match `expected_ip` exactly.
- HTTP fetches SHALL disable redirects (30x) and system proxies, and SHALL use an opener without `FileHandler` or `FTPHandler`.
- `parse_upnp_location_xml` SHALL reject XML containing `<!DOCTYPE` or `<!ENTITY` declarations (and forbid expat entity declarations) to prevent internal DTD expansion.
- `LANInventoryPoller` SHALL bound concurrent UPnP `LOCATION` fetches with a semaphore and pass each SSDP reply's source IP as `expected_ip`; `probe_ssdp` SHALL bound collected responses.

#### Scenario: Non-HTTP or loopback/metadata LOCATION URL is rejected
- **WHEN** `fetch_upnp_location` receives `file:///etc/passwd`, `http://127.0.0.1:8080/desc.xml`, `http://169.254.169.254/latest/meta-data/`, or `http://example.com/desc.xml`
- **THEN** no network or filesystem access occurs and `(None, None)` is returned

#### Scenario: Cross-host LOCATION mismatch is rejected
- **WHEN** an SSDP reply from `192.168.1.20` advertises `LOCATION: http://192.168.1.1/desc.xml` and `fetch_upnp_location` is called with `expected_ip="192.168.1.20"`
- **THEN** the fetch is rejected and `(None, None)` is returned

#### Scenario: HTTP 30x redirect is blocked
- **WHEN** an allowed LAN UPnP endpoint responds with `302 Found` pointing elsewhere
- **THEN** the redirect is not followed and `(None, None)` is returned

#### Scenario: XML DTD entity bomb is rejected
- **WHEN** `parse_upnp_location_xml` receives XML with `<!DOCTYPE` or `<!ENTITY` declarations
- **THEN** it returns `(None, None)` without expanding entities

### Requirement: NBNS Status Response handling SHALL honour RFC 1002 QDCOUNT and verify transaction ID and source IP
`parse_nbns_status_response` SHALL inspect the NBNS header (`QDCOUNT`, `ANCOUNT`, response QR flag, and optional `expected_txn_id`) and skip exactly `QDCOUNT` question records before parsing the NBSTAT (`0x0021`) answer record, supporting both RFC 1002 §4.2.18 `QDCOUNT=0` responses and `QDCOUNT=1` mirrored-question responses while respecting `RDLENGTH`. Active NBNS probing (`_nbns_one`) SHALL verify that each UDP reply's source IP matches the queried target IP and its `txn_id` matches the sent query.

#### Scenario: RFC 1002 QDCOUNT=0 response parses cleanly
- **WHEN** a Windows/Samba host returns an NBNS Status Response with `QDCOUNT=0`, `ANCOUNT=1`, and the NBSTAT answer starting at byte 12
- **THEN** `parse_nbns_status_response` extracts the name table and `workstation_name` returns the unique `0x00` workstation name

#### Scenario: Mismatched transaction ID or spoofed source IP is ignored
- **WHEN** a reply carries a different `txn_id` than the query or arrives from a different source IP
- **THEN** it is discarded rather than attributed to the queried host
