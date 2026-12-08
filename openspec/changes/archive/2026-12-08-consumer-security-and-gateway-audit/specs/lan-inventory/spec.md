## ADDED Requirements

### Requirement: LAN classification SHALL detect IEEE 802.3 randomized (LAA) MAC addresses
`lan_classify.is_random_mac(mac)` SHALL identify locally administered unicast MAC addresses (`(first_octet & 0x02) != 0` and `(first_octet & 0x01) == 0`, supporting both `:` and `-` separators), and `LANHost.is_randomised_mac` SHALL delegate to it so consumers can reliably distinguish iOS/Android Private Wi-Fi Addresses from multicast or globally unique hardware MACs.

#### Scenario: Locally administered unicast MAC is flagged as random
- **WHEN** `is_random_mac("da:a1:19:01:02:03")` is called
- **THEN** it returns `True`, whereas a globally unique OUI MAC like `"3c:22:fb:01:02:03"` returns `False`
