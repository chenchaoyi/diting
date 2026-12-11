## ADDED Requirements

### Requirement: Insights do not re-alert on stale already-reported observations
`InsightEngine` SHALL track the newest contributing observation timestamp for each rolling-window detector and SHALL NOT re-emit an insight after its cooldown expires unless at least one newer observation arrived after the previous emission. Upon observing a `network_change` event, `InsightEngine` SHALL clear queued unfamiliar arrivals and suppress `new_device_cluster` for a brief grace window so switching networks does not trigger a false arrival-cluster alert.

#### Scenario: Single loss burst fires only once across rolling window
- **WHEN** a single `loss_burst` occurs and `collect()` is called at `t0` and again after the 300-second cooldown while the observation is still within the 600-second rolling window
- **THEN** `loss_observed` fires only at `t0` and remains silent until a newer `loss_burst` arrives
