# Design
- Add `FamiliarityStore.unmute(key_or_code) -> bool` clearing `muted_until` (and pruning pure mute-only records with zero sightings/trust).
- Update `runtime.apply_feedback_command` so `alert.mute` with `duration_s <= 0` clears `alert:<code>` (and bare `<code>`) and flushes disk state.
