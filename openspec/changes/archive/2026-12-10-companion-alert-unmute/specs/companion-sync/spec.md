## ADDED Requirements

### Requirement: Companion `alert.mute` with non-positive duration SHALL unmute active rules
`apply_feedback_command()` SHALL clear any active mute for `alert:<code>` (and bare `<code>`) via `FamiliarityStore.unmute()` and flush state to disk when receiving an `alert.mute` command with `duration_s <= 0`.

#### Scenario: Mobile unmutes a previously muted alert code
- **WHEN** `apply_feedback_command()` receives `{"cmd": "alert.mute", "args": {"code": "latency_spike", "duration_s": 0}}` while `alert:latency_spike` is muted
- **THEN** `FamiliarityStore.is_muted("alert:latency_spike")` immediately returns `False` and `apply_feedback_command()` returns `True`
