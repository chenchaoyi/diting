## ADDED Requirements

### Requirement: Non-Apple payload-equality display merge
`merge_for_display()` SHALL collapse non-Apple BLE devices sharing the same `(vendor_id, name)` and identical non-trivial `manufacturer_hex` (`len >= 8` hex chars) regardless of RSSI separation, capped at `_PAYLOAD_FUSE_MAX_ACTIVE` members per payload so generic payloads fall back to the RSSI heuristic.

#### Scenario: Non-Apple device rotates MAC with >10 dB RSSI shift
- **WHEN** two non-Apple BLE advertisements share `(vendor_id, name)` and identical non-trivial `manufacturer_hex` with RSSIs `-52 dBm` and `-74 dBm`
- **THEN** `merge_for_display()` folds them into a single row with `merged_count == 2` while Apple devices remain subject to the RSSI window
