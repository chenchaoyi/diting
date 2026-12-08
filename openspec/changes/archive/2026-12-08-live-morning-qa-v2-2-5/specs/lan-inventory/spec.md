## ADDED Requirements

### Requirement: Reachable gateway fallback when ARP cache omits router_ip
When `conn.router_ip` answers the ICMP sweep but does not appear in the kernel ARP table, `LANInventoryPoller` SHALL retain a gateway `LANHost` entry (`is_gateway=True`, `device_class="router"`, measured RTT/TTL) and seamlessly replace it if ARP later resolves the gateway's MAC.

#### Scenario: Corporate or VPN network with empty ARP cache and reachable gateway
- **WHEN** `arp -an` returns no entry for `conn.router_ip` but `_sweep()` records an ICMP reply for `conn.router_ip`
- **THEN** the emitted `LANInventoryUpdate` includes the gateway host with `is_gateway=True`, `ip=conn.router_ip`, and `last_rtt_ms` populated
