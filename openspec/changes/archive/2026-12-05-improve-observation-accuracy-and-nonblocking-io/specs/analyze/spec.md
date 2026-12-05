## ADDED Requirements

### Requirement: Offline analysis SHALL sort by epoch, attribute post-roam events via binary search, bucket multi-day population by date-hour, and exclude heartbeats from off-hours ratios
Multi-file `diting analyze` loading SHALL sort merged events by parsed UTC epoch rather than lexicographical ISO strings. `aggregate_per_network()` SHALL track `roam` transitions alongside `connection_update`/`link_state` and resolve context via `bisect_right` ($O(\log M)$). `aggregate_ble_population()` SHALL bucket device presence by `(date, hour)` instead of bare `hour` (0–23). The T4 off-hours activity heuristic SHALL exclude periodic heartbeat and metadata events (`session_meta`, `link_sample`, `scan_summary`) from event-share denominators and numerators.

#### Scenario: Mixed timezone offsets sort chronologically by epoch
- **WHEN** two JSONL files contain events with `+08:00` and `+00:00` offsets representing out-of-lex-order instants
- **THEN** sorting orders them by true epoch instant

#### Scenario: Heartbeat link_sample lines alone do not trigger off-hours activity
- **WHEN** an overnight office log contains only `link_sample` and `scan_summary` lines during quiet hours
- **THEN** the T4 off-hours activity insight does not fire
