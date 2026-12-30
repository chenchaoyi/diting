# cli Delta Specification

## ADDED Requirements

### Requirement: `diting report` SHALL summarize 7×24 network stability, fault attribution, jitter time-of-day patterns, and newcomer device dwell
The CLI SHALL provide `diting report [--days <N>] [--markdown] [--json]` backed by `diting.weekly_report.build_weekly_report()`. Over the requested window (default `7` days, validated as a finite number in `(0, 36500]`), the report SHALL compute:
- `score` (`0..100`) and `grade` (`"A"` | `"B"` | `"C"` | `"D"`),
- interval-merged `uptime_pct`, `outage_count`, and `total_downtime_s`,
- fault attribution across `wan` (ISP upstream), `router` (local gateway), and `wifi` (local association),
- 7-day `daily_buckets` (date, outage count, downtime seconds, spike count, daily score, and sparkline string),
- 24-hour local time-of-day distribution and `peak_issue_window` (e.g. `"14:00-16:00"` when outages/spikes cluster, or `null` when clean),
- newcomer and unfamiliar device dwell summary from `FamiliarityStore` (`new_lan_count`, `new_ble_count`, `unconfirmed_lan_count`, and top lingering unconfirmed devices with `days_seen` and `dwell_ewma_s`).

#### Scenario: Machine-readable JSON report
- **WHEN** the user runs `diting report --days 7 --json`
- **THEN** stdout prints one valid JSON object with English keys (`days`, `score`, `grade`, `uptime_pct`, `attribution`, `daily_buckets`, `sparkline`, `peak_issue_window`, `devices`) and exits 0

#### Scenario: Invalid `--days` fails closed with exit code 2
- **WHEN** the user runs `diting report --days nan --json` or `diting report --days 0`
- **THEN** the CLI emits a structured error and exits with code 2

### Requirement: `diting companion pair` and `diting companion unpair` SHALL support `--json`
`diting companion pair [--relay <URL>] [--json]` SHALL emit `{"paired": true, "channel": ..., "relay_url": ..., "qr_uri": ..., "camera_enabled": false}` on stdout without ASCII QR art when `--json` is passed, and `diting companion unpair [--json]` SHALL emit `{"paired": false, "removed": <bool>}` when `--json` is passed.

#### Scenario: Menu Bar or agent mints pairing via JSON CLI
- **WHEN** `diting companion pair --json` is executed
- **THEN** stdout contains a single parseable JSON object carrying a valid `diting-pair://v4/...` `qr_uri`, `channel`, and `relay_url`, and the state file is saved with `0600` permissions
