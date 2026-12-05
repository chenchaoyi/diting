## ADDED Requirements

### Requirement: Analyzer SHALL parse each event timestamp at most once per `analyze()` call
`analyze()` SHALL parse each input event's ISO-8601 `ts` string at most once during a single pass across core statistics, observability summaries, cross-session aggregations, and heuristics, avoiding redundant per-aggregator timestamp parsing on multi-day captures while producing identical report output.

#### Scenario: Long-timeline capture parses timestamps once per event
- **WHEN** `analyze()` processes a multi-hour capture with cross-session aggregations enabled
- **THEN** `_parse_ts()` is invoked at most `len(events)` times and the resulting `Report` matches standalone per-aggregator outputs identically
