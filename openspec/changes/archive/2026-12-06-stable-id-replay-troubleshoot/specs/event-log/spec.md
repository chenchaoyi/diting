## ADDED Requirements

### Requirement: Event logs SHALL optionally stamp a local salted truncated HMAC `stable_id`
When a `FamiliarityStore` is attached, BLE and LAN events whose entity yields a non-empty `familiarity_key` SHALL carry a local-only `"stable_id"` field computed as a truncated HMAC-SHA256 using a per-host secret salt stored with `0600` permissions alongside the familiarity store. `"stable_id"` SHALL be included in `LOCAL_ONLY_FIELDS` so it is never transmitted over the companion relay wire.

#### Scenario: Rotating BLE UUIDs share one opaque `stable_id`
- **WHEN** the same physical BLE device is logged under two different rotating UUIDs with a wired `FamiliarityStore`
- **THEN** both `ble_device_seen` JSONL lines carry the identical `sid:ble:<hex>` `stable_id` without exposing the raw manufacturer payload
