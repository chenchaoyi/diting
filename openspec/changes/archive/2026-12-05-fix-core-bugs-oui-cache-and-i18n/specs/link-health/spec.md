## ADDED Requirements

### Requirement: LatencyPoller SHALL enqueue the recorded LatencySample so spike detection fires reliably
`LatencyPoller._record()` SHALL return the `mono`-stamped `LatencySample` stored in `_history`, and `_probe_loop()` SHALL enqueue that exact recorded sample. Downstream consumers (`CaptureEngine`, `DitingApp`) SHALL compare the detected spike against the sample by value equality (`spike == sample`) so `latency_spike` events are never silently dropped due to object-identity mismatch.

#### Scenario: Recorded spike sample matches detect_latency_spike output
- **WHEN** a latency sample recorded by `LatencyPoller._record()` triggers `detect_latency_spike(history)`
- **THEN** the enqueued sample equals the returned spike and emits a `LatencySpikeEvent`
