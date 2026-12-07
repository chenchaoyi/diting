## ADDED Requirements

### Requirement: Resilient JSONL parsing and router-scoped loss heuristics
`parse_jsonl()` SHALL tolerate truncated trailing UTF-8 byte sequences without raising `UnicodeDecodeError`, `analyze()` SHALL normalize missing or null event `"type"` fields to `"unknown"`, `distinct_router_ips` and the stale-gateway heuristic SHALL only consider router-targeted loss bursts, and `analyze --since` SHALL preserve the latest pre-cutoff `session_meta` context without stretching `span_start`.

#### Scenario: Truncated UTF-8 tail or null type in JSONL log
- **WHEN** a log ends with an incomplete multi-byte UTF-8 sequence or contains a JSON object with `"type": null`
- **THEN** `parse_jsonl()` and `analyze()` complete cleanly and `render_text()` renders without raising `UnicodeDecodeError` or `TypeError`

#### Scenario: WAN-only loss bursts after a roam
- **WHEN** a session has a roam and ≥5 `loss_burst` events targeting `"wan"` (`1.1.1.1`) with zero router loss bursts
- **THEN** `distinct_router_ips` excludes the WAN IP and the stale-gateway heuristic does not fire

#### Scenario: Windowed analysis preserves pre-cutoff session_meta
- **WHEN** `diting analyze --since 1h` runs on a log whose `session_meta` was emitted 3 hours earlier
- **THEN** the resulting report retains the recorded `scene` and monitoring coverage while keeping `span_start` within the 1-hour window
