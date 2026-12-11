## ADDED Requirements

### Requirement: Checkup BLE tracker detection SHALL distinguish separated offline beacons from nearby Apple devices and Fast Pair headphones
`assess_ble_surveillance()` SHALL flag Apple `0x004C` type `0x12` advertisements as trackers ONLY when the declared `0x12` TLV length is `>= 21` (separated/offline beacon) and no `0x07` AirPods/Beats TLV or non-tracker Apple hardware class is present; it SHALL detect Google Find My Device Network via `FEAA` service data frame `0x40`/`0x41` rather than Google Fast Pair (`FE2C`).

#### Scenario: Nearby Apple heartbeat and Fast Pair headphones do not trigger tracker findings
- **WHEN** `assess_ble_surveillance()` evaluates `4c0012020002`, an AirPods Pro compound frame (`4c001202...0711...`), or a `FE2C` headphone
- **THEN** it returns `None`

### Requirement: Gateway DNS audit SHALL separate local Fake-IP TUN proxies from DNS NXDOMAIN hijacking
`probe_dns_health()` SHALL resolve two distinct random `.invalid` hostnames and `classify_nxdomain_probe()` SHALL classify rotating private/CGNAT IPs or RFC 2544 `198.18.0.0/15` responses as `dns_fake_ip_proxy = True` with `dns_nxdomain_hijacked = False`.

#### Scenario: Rotating TUN Fake-IP proxy does not trigger a DNS hijack finding
- **WHEN** two distinct `.invalid` queries resolve to `172.19.3.87` and `172.19.3.88`
- **THEN** `classify_nxdomain_probe()` returns `(False, True, ("172.19.3.87", "172.19.3.88"))`
