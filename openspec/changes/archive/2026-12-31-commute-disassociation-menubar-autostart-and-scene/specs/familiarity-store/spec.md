## MODIFIED Requirements

### Requirement: Familiarity keying SHALL exclude rotating Continuity/CDP and all-zero BLE payloads and auto-confirm local self and gateway LAN hosts
`familiarity_key("ble", ...)` SHALL NOT use raw `manufacturer_hex` as a per-device key for rotating continuity, telemetry, or test company IDs (`0x004C` Apple, `0x0006` Microsoft CDP/Swift Pair, `0x0075` Samsung Continuity, `0x00E0` Google Fast Pair/Nearby, `0x011B` HPE Aruba AP telemetry, `0x012D` Sony, `0x027D` Huawei Share/Nearby, `0x038F` Xiaomi mutating frame counter, `0x079A` OPPO HeyTap, `0x09C6` Honor MagicRing, `0xFFFF` Bluetooth SIG reserved/test) or constant/sparse-zero manufacturer payloads, falling back to `service_data_id`, `(vendor_id, name)`, or coarse vendor group (`ble:vg:<vendor>`) as applicable. `FamiliarityStore` SHALL purge unpinned legacy rotating/non-identifying raw `ble:<hex>` records on load/prune, bound BLE entities under a dedicated per-kind quota so BLE churn never evicts `lan:`/`ap:`/`bonjour:` baselines, skip disk rewrites on clean `flush()` ticks while securing `.lock` files with `0o600`, and persist optional LAN enrichment (`label`, `device_class`, `last_ip`, `scenes_seen`, `last_ssid`). `build_lan_snapshot_payload()` SHALL default `trust_state` to `"confirmed"` for `is_self` and `is_gateway` LAN hosts (unless explicitly marked `"suspicious"`), and `build_weekly_report()` SHALL filter single-sighting transient BLE passers-by from `new_ble_count`, scope `unconfirmed_lan_count` / `top_unconfirmed` away from foreign-scene office colleagues when running at `home`, and render readable labels for Private Wi-Fi (locally-administered randomized MAC) hosts.

#### Scenario: Rotating Microsoft CDP beacon does not mint unique per-packet familiarity keys
- **WHEN** two rotated Microsoft CDP BLE advertisements (`vendor_id=0x0006`, `manufacturer_hex="060001092022aaaa..."` and `"060001092022bbbb..."`, `vendor="Microsoft"`) are keyed without a device name
- **THEN** both resolve to the single vendor-group key `"ble:vg:Microsoft"` rather than two distinct `ble:0600...` keys

#### Scenario: Legacy Aruba and Microsoft raw hex bloat self-heals on FamiliarityStore load without evicting LAN baselines
- **WHEN** a persisted `diting-familiarity.json` contains unpinned `ble:1b01...` (`0x011B`) and `ble:0600...` (`0x0006`) keys alongside `lan:` and `ap:` records
- **THEN** opening and pruning `FamiliarityStore` purges the unpinned rotating raw-hex BLE records while retaining every `lan:` and `ap:` record

#### Scenario: Self Mac and default gateway default to confirmed in LAN snapshot and weekly report
- **WHEN** `build_lan_snapshot_payload()` serializes a `LANHost` with `is_self=True` or `is_gateway=True` and no explicit `"suspicious"` override
- **THEN** the emitted host entry carries `"trust_state": "confirmed"` and is excluded from unconfirmed lingering LAN counts
