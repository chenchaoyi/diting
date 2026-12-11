## ADDED Requirements

### Requirement: Anonymized analysis reports redact local source paths and raw BLE payloads
When `--anonymize` is active, `report_to_dict` and `render` SHALL redact local filesystem paths (`source_paths` / `header_path`) to opaque file handles (`FILE_N`), and `scrub_event` SHALL scrub `service_data_id` and `manufacturer_hex` alongside other identifying BLE fields.

#### Scenario: Anonymized JSON report hides filesystem paths
- **WHEN** `report_to_dict` is called with an active `Anonymizer` on a report loaded from `/Users/alice/run.jsonl`
- **THEN** `source_paths` contains `["FILE_1"]` and no raw local path appears in the output
