## ADDED Requirements

### Requirement: Active mDNS browse query SHALL target RFC 6763 `_services._dns-sd._udp.local.`
`BonjourPoller.send_meta_query()` SHALL emit a PTR query for `_services._dns-sd._udp.local.` (RFC 6763 §9 service type enumeration domain), not `_services._dns-sd._meta._tcp.local.`.

#### Scenario: Meta-query targets the RFC 6763 service enumeration domain
- **WHEN** `BonjourPoller.send_meta_query()` runs with an active `Zeroconf` instance
- **THEN** the outgoing PTR question name is `_services._dns-sd._udp.local.`

### Requirement: Bundled OUI and SIG UUID registries SHALL be cached in-process and stored without duplicate copies
`load_wifi_ouis`, `load_ouis`, `load_ouis_layered`, `load_gatt_services`, and `load_member_uuids` SHALL cache parsed JSON tables in-process keyed by `(resolved_path, mtime_ns, size)` so repeated lookups do not re-read multi-megabyte JSON files from disk. BLE and Wi-Fi OUI loaders SHALL share the single canonical `wifi_ouis.json` / `wifi_ouis_ma_m.json` / `wifi_ouis_ma_s.json` files under `src/diting/data/` without duplicate `bluetooth_ouis*.json` copies.

#### Scenario: Repeated OUI lookups reuse cached table without re-reading disk
- **WHEN** `load_wifi_ouis()` or `load_ouis()` is called repeatedly for the same unchanged file
- **THEN** JSON parsing executes only once and subsequent calls hit the cache
