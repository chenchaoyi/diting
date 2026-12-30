## ADDED Requirements

### Requirement: Companion sync SHALL emit initial RTT promptly, batch `.seq` disk writes per flush, and reuse active empty BLE caches
`DesktopStatusThrottle` SHALL include `(gateway_rtt_ms is not None, wan_rtt_ms is not None, weekly_summary grade)` in its immediate change signature so the first post-boot RTT measurement is enqueued immediately rather than waiting for the `300s` steady interval. `CompanionSink` SHALL allocate monotonic envelope `seq` numbers in memory under `_lock` during `offer` / `offer_silent` / `offer_audit` and persist the `.seq` cursor file once per `flush()` batch off the UI thread without resurrecting `.seq` after unpair. Remote `checkup.run` handlers SHALL pass `ble_devices=[]` (not `None`) when BLE monitoring is active with zero nearby advertisements so `run_room_checkup` does not spawn a duplicate `ble-scan` helper.

#### Scenario: First RTT measurement after daemon boot emits desktop_status immediately
- **WHEN** `DesktopStatusThrottle` emits an initial boot `desktop_status` with `gateway_rtt_ms=None` and `1.2s` later receives a payload with `gateway_rtt_ms=3.1`
- **THEN** `should_emit` returns `True` immediately without waiting `300s`

#### Scenario: Batch offer allocates sequence numbers in memory and persists once on flush
- **WHEN** `CompanionSink.offer` is called 20 times before a single `CompanionSink.flush()`
- **THEN** envelopes receive strictly monotonic `seq` `1..20` with zero per-offer `.seq` disk writes and `.seq` records `last_seq == 20` on `flush()`
