## ADDED Requirements

### Requirement: SessionStore SHALL verify recorded PID start time before reporting running or sending SIGTERM
`SessionStore.start()` SHALL record the spawned process's start timestamp (`pid_start_time`) when available. `live_status()` and `stop()` SHALL treat a PID whose current OS start timestamp differs from `pid_start_time` as `exited` and SHALL NOT send `SIGTERM` to a recycled unrelated PID.

#### Scenario: Recycled PID with mismatched start time is not signalled
- **WHEN** a session record holds a live PID whose OS start time differs from the recorded `pid_start_time`
- **THEN** `live_status()` returns `"exited"` and `stop()` does not call `os.kill`
