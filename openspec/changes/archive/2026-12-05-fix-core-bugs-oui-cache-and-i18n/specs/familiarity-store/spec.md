## ADDED Requirements

### Requirement: Anonymous Apple Continuity devices SHALL NOT collapse into a single familiarity key, and day buckets SHALL use local timezone
`familiarity_key("ble", ...)` SHALL require a non-empty `name` to emit a `ble:vn:` key and SHALL return `None` for anonymous Apple Continuity advertisements (`vendor_id == 0x004C` with no `service_data_id` and no `name`) rather than collapsing every unknown Apple device into `ble:vn:76/` or `ble:vg:Apple, Inc.`. Named Apple devices (`vendor_id == 0x004C` with a non-empty `name`) SHALL continue to resolve to `ble:vn:76/<name>`.

`FamiliarityStore` SHALL normalize all observed and loaded timestamps to the host's local timezone (`dt.astimezone()`) so distinct-day bucketing is consistent across UTC-aware pollers (BLE/Bonjour/LAN) and local-naive pollers (Wi-Fi).

#### Scenario: Anonymous Apple Continuity advertisement returns None
- **WHEN** `familiarity_key("ble", manufacturer_hex="4c00120200010000", vendor_id=0x004C, name=None, vendor="Apple, Inc.")` is called
- **THEN** it returns `None` so distinct anonymous Apple devices are never merged into one habitual record

#### Scenario: Named Apple peripheral retains its vendor-name key
- **WHEN** `familiarity_key("ble", vendor_id=0x004C, name="Magic Keyboard")` is called
- **THEN** it returns `"ble:vn:76/Magic Keyboard"`

#### Scenario: UTC-aware sighting buckets on local calendar day
- **WHEN** an aware timestamp in UTC crosses midnight relative to the host's local timezone
- **THEN** `observe_seen` records the local calendar date (`ts.astimezone().date().isoformat()`) in `record.days`
