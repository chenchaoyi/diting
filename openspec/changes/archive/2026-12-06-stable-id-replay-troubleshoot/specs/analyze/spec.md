## ADDED Requirements

### Requirement: Analyzer SHALL prefer `stable_id` when computing BLE device identity and scrub it under `--anonymize`
`_ble_stable_key()` SHALL prefer a non-empty `stable_id` field on JSONL rows before falling back to reconstructing a coarse key from `name`/`vendor`, and `Anonymizer` / `scrub_event()` SHALL replace `stable_id` with a stable handle when `--anonymize` is enabled.

#### Scenario: Population count uses `stable_id` across rotating identifiers
- **WHEN** `aggregate_ble_population()` reads anonymous BLE sightings that share a `stable_id` across different rotating `identifier` values
- **THEN** they are counted as one distinct physical device rather than unkeyable sightings
