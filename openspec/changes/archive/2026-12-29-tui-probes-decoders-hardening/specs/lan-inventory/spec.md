## ADDED Requirements

### Requirement: Gateway UPnP IGD auditing SHALL block link-local/IMDS and cross-host SSRF and escape SOAP attributes
`gateway_audit.is_lan_http_url()` SHALL permit RFC 1918 IPv4 addresses only (rejecting link-local `169.254.0.0/16` / IMDS and embedded URL credentials) and SHALL enforce `expected_ip` when supplied. `parse_ssdp_igd_location()` and `parse_igd_control_url()` SHALL validate URLs against `expected_ip` (pinned to `gateway_ip` or the SSDP responder IP in `probe_upnp_igd()`). `build_upnp_port_mapping_soap()` SHALL XML-escape `service_type` using attribute quoting.

#### Scenario: Link-local IMDS and cross-host controlURL are rejected
- **WHEN** `is_lan_http_url("http://169.254.169.254/latest/meta-data/")` or `parse_igd_control_url(xml_pointing_to_other_host, "http://192.168.1.1:1900/root.xml", expected_ip="192.168.1.1")` is called
- **THEN** both are rejected (`False` / `None`)
