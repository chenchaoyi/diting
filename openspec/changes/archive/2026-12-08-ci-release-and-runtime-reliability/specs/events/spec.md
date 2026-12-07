## ADDED Requirements

### Requirement: Runtime pollers, event logging, threat detection, familiarity retention, and companion transport SHALL handle failure, cancellation, rotation, and unpair cleanly

`EventLogger` SHALL survive rotation `OSError` without raising `ValueError`, `WiFiPoller` SHALL run `get_connection()` off the event loop, helper invocations SHALL route through `_helper_argv()` and close pipes cleanly, `ThreatEngine` SHALL detect roam `security_downgrade` and avoid perpetual `follows_you` alert loops, `FamiliarityStore._prune()` SHALL retain trusted/muted records, `LANInventoryPoller`/`LatencyPoller`/`BonjourPoller` SHALL exit cleanly on `stop()`, `CompanionSink` SHALL serialize sequence allocation with enqueue and halt on WS unpair, `CameraSessionDriver` SHALL clean up on stream EOF, `ws_client` SHALL reassemble fragmented frames and parse bare HTTP status codes, and the relay SHALL prevent concurrent TOFU 500s and unpair resurrection.

#### Scenario: `EventLogger` recovers after rotation `OSError`
- **WHEN** log rotation fails with `OSError` when opening the new file
- **THEN** subsequent `emit_*` calls do not raise `ValueError: I/O operation on closed file`

#### Scenario: `ThreatEngine` detects roam downgrade and does not storm `follows_you`
- **WHEN** a Mac roams from WPA2 to Open on the same SSID, or a BLE device triggers `follows_you` in epoch 1 without entering any new epoch
- **THEN** `security_downgrade` fires on the roam, and subsequent `collect()` calls do not re-fire `follows_you` for the same epoch count

#### Scenario: Relay concurrent TOFU succeeds and unpair blocks resurrection
- **WHEN** two peers POST concurrently to a new channel, or a peer writes after `DELETE /v1/channel/:id`
- **THEN** concurrent TOFU succeeds without HTTP 500, and writes after unpair return HTTP 403 instead of recreating the deleted channel
