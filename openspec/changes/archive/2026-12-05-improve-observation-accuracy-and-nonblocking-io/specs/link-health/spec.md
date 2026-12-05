## ADDED Requirements

### Requirement: Latency probing SHALL avoid IPv6-to-IPv4 ping mismatches
`_resolve_dns_anchor()` SHALL prefer IPv4 DNS server addresses when auto-detecting the WAN anchor so `/sbin/ping` does not fail 100% against an IPv6 DNS server on dual-stack networks. When an explicit IPv6 target is configured and the default `/sbin/ping` binary is used, `LatencyPoller` SHALL invoke `/sbin/ping6` with IPv6-compatible flags.

#### Scenario: Dual-stack DNS prefers IPv4 anchor
- **WHEN** system DNS servers list an IPv6 address first and an IPv4 address second
- **THEN** `_resolve_dns_anchor()` returns the IPv4 address
