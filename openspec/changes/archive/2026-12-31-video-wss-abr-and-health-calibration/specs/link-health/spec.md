## MODIFIED Requirements

### Requirement: Outage tracking SHALL suppress router ICMP CoPP drops when WAN transit is healthy and discard sleep/suspend gaps
`OutageTracker` SHALL suppress opening `"router"` `OutageRecord` episodes (and `CaptureEngine` / `DitingApp` SHALL suppress `"router"` `loss_burst` alerts) while `"wan"` probes succeeded within the trailing 8 seconds and `"wan"` is not in an active outage (`_consec_losses["wan"] < loss_threshold`), while still recording `"router"` outages normally when `"wan"` is unconfigured or in outage. `build_weekly_report()` SHALL exclude isolated short (`< 30s`) `"router"` `loss_burst` records that have zero overlapping `"wan"` or `"wifi"` outages, compute `uptime_pct` over the same monitored observation span as `score`, and ensure multi-day overall `score` remains bounded consistently with monitored `daily_scores` (never scoring below `min(daily_scores)`). When wall-clock vs monotonic drift (`(dt_wall - dt_mono) > 5.0s`) or an inter-sample monotonic stall (`> 20.0s`) indicates system sleep or process suspend, `OutageTracker` SHALL clear in-flight active outages and loss streaks without recording sleep as downtime and arm a `12.0s` post-wake re-association grace window.

#### Scenario: Router drops ICMP echoes while WAN TCP/53 succeeds
- **WHEN** `"wan"` probes succeed every second while `"router"` drops 10 consecutive ICMP echoes due to router CoPP rate-limiting
- **THEN** `OutageTracker` records zero `"router"` outages and emits zero `"router"` `loss_burst` events

#### Scenario: Router drops ICMP echoes while WAN TCP/53 succeeds with single-packet jitter
- **WHEN** `"wan"` succeeds within the trailing 8 seconds (including at most 1 transient lost WAN sample below `loss_threshold`) while `"router"` drops 10 consecutive ICMP echoes due to router CoPP rate-limiting
- **THEN** `OutageTracker` records zero `"router"` outages and emits zero `"router"` `loss_burst` events

#### Scenario: Multi-day weekly report score stays consistent with monitored daily scores and ignores isolated CoPP blips
- **WHEN** Day 1 has historical isolated `< 30s` `"router"` `loss_burst` blips with zero `"wan"`/`"wifi"` outages and Day 2 has 20 latency spikes across a 24h monitored span
- **THEN** `build_weekly_report()` excludes isolated CoPP blips from data-plane downtime, aligns `uptime_pct` with the monitored span, and never computes an overall `score` lower than `min(daily_scores)`

#### Scenario: Mac lid-close sleep and wake re-association
- **WHEN** an active probe loop resumes with `dt_wall = 3600s` and `dt_mono = 0.2s` followed by `8s` of post-wake Wi-Fi re-association drops
- **THEN** pre-sleep in-flight streaks are discarded and zero outage downtime is billed for the sleep or `12s` wake grace window
