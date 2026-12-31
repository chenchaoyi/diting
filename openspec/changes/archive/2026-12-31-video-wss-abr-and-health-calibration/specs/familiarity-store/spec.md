## ADDED Requirements

### Requirement: Familiarity keying SHALL exclude rotating Continuity/CDP and all-zero BLE payloads and auto-confirm local self and gateway LAN hosts
`familiarity_key("ble", ...)` SHALL NOT use raw `manufacturer_hex` as a per-device key for rotating continuity/discovery company IDs (`0x004C` Apple, `0x0006` Microsoft CDP/Swift Pair, `0x0075` Samsung Continuity) or all-zero manufacturer data payloads, falling back to `service_data_id`, `(vendor_id, name)`, or coarse vendor group (`ble:vg:<vendor>`) as applicable. `build_lan_snapshot_payload()` SHALL default `trust_state` to `"confirmed"` for `is_self` and `is_gateway` LAN hosts (unless explicitly marked `"suspicious"`), and `build_weekly_report()` SHALL format `vn:<vid>/<name>` BLE keys without raw `vn:` prefixes while excluding self-hostnames, all-zero payloads, and legacy rotating `06000109...` records from `top_unconfirmed`.

#### Scenario: Rotating Microsoft CDP beacon does not mint unique per-packet familiarity keys
- **WHEN** two rotated Microsoft CDP BLE advertisements (`vendor_id=0x0006`, `manufacturer_hex="060001092022aaaa..."` and `"060001092022bbbb..."`, `vendor="Microsoft"`) are keyed without a device name
- **THEN** both resolve to the single vendor-group key `"ble:vg:Microsoft"` rather than two distinct `ble:0600...` keys

#### Scenario: Self Mac and default gateway default to confirmed in LAN snapshot and weekly report
- **WHEN** `build_lan_snapshot_payload()` serializes a `LANHost` with `is_self=True` or `is_gateway=True` and no explicit `"suspicious"` override
- **THEN** the emitted host entry carries `"trust_state": "confirmed"` and is excluded from unconfirmed lingering LAN counts
