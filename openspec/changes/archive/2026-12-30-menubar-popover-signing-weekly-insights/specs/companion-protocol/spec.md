# companion-protocol Delta Specification

## ADDED Requirements

### Requirement: `desktop_status` SHALL carry an optional additive `weekly_summary` object on Protocol v4
Within `companion-protocol` `v4`, the silent `desktop_status` payload SHALL accept an optional `"weekly_summary"` JSON object (`obj` tag) summarizing the Mac's rolling 7-day stability (`score`, `grade`, `uptime_pct`, `outage_count`, `total_downtime_s`, `wan_outages`, `router_outages`, `wifi_outages`, `peak_issue_window`, `sparkline`, `daily_scores`, `new_lan_count`, `unconfirmed_lan_count`, and `top_unconfirmed`). Older `v4` consumers SHALL ignore unknown optional keys; updated mobile consumers SHALL render the 7-day network health and unfamiliar dwell card on `Remote -> Overview` and `Remote -> Security`.

#### Scenario: `desktop_status` with `weekly_summary` validates against v4 event schema
- **WHEN** the desktop emits a `desktop_status` event including `weekly_summary`
- **THEN** `validate_event` and `event.schema.json` accept the event without bumping the protocol major version
