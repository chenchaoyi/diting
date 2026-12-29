# Delta for environment-monitor

## ADDED Requirements

### Requirement: Physical-radio deduplication for RF-stir events and co-located fusion
`EnvironmentMonitor.fire_events()` SHALL group candidate BSSIDs by physical radio (inventory AP name when resolved, otherwise `/44` BSSID prefix) so multiple virtual SSIDs on the same physical AP emit at most one `RFStirEvent` per episode and count as a single physical AP for `co_located` redundancy fusion.

#### Scenario: Four virtual SSIDs on one physical AP emit one medium-confidence stir event
- **WHEN** four co-located virtual BSSIDs sharing the same `/44` physical radio prefix (`aa:bb:cc:dd:ee:60`..`:63`) spike simultaneously
- **THEN** `fire_events()` emits exactly 1 `RFStirEvent` with `confidence == "medium"` rather than 4 `high`-confidence events
