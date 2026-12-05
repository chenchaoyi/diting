## ADDED Requirements

### Requirement: EnvironmentMonitor SHALL adapt spike windows to scan-cadence neighbors and report true excursion duration
When an AP's observed inter-sample cadence exceeds half the configured `spike_window_s` (e.g. neighbor APs scanned every ~7 s), `EnvironmentMonitor` SHALL widen that AP's effective spike window to span at least 3 samples (`median_gap * 3.5`, bounded by `baseline_window / 3`) so neighbor σ remains computable while 1 Hz associated APs keep the configured window. `RFStirEvent.duration_s` SHALL reflect the duration of the active excursion above threshold rather than total history age.

#### Scenario: 7-second neighbor scans produce computable sigma
- **WHEN** a neighbor AP is sampled every 7 seconds for several cycles with a sudden RSSI excursion
- **THEN** `EnvironmentMonitor` computes non-None baseline and current σ and detects the stir
