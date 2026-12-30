# link-health Specification Delta

## ADDED Requirements

### Requirement: OutageTracker SHALL log sustained connectivity outages and expose them via CLI
`OutageTracker` SHALL detect sustained gateway/WAN loss bursts (default 3
consecutive lost samples) and Wi-Fi disassociations, record each outage
interval on recovery (start, end, duration, target, cause, peak loss %,
optional SSID/gateway) to a bounded `0600` JSONL log (`diting-outages.jsonl`),
and ignore isolated single-packet drops. `diting outages [--json] [--days N]`
SHALL report outage history and uptime statistics.

#### Scenario: Single dropped packet does not log an outage, sustained burst does
- **WHEN** one lost WAN sample is followed by a reply, and later three consecutive lost WAN samples are followed by a reply
- **THEN** the isolated single drop is ignored while the sustained burst logs one outage record with start/end/duration returned by `diting outages --json`
