## ADDED Requirements

### Requirement: Multi-Day Outage Retention and Cross-Midnight Daily Bucketing

`OutageStore.read_recent()` SHALL retain any outage whose `ended_at` falls on or after the rolling window cutoff, and `build_weekly_report()` SHALL attribute downtime from cross-midnight outages across every calendar day overlapped by the outage interval.

#### Scenario: Overnight outage splits downtime across both calendar days

- **WHEN** an outage starts at `23:30` local time on Day 1 and recovers at `02:30` local time on Day 2
- **THEN** Day 1's daily bucket records `1800s` of downtime and Day 2's daily bucket records `9000s` of downtime rather than `0s`
