## ADDED Requirements

### Requirement: `CompanionScreen` SHALL honor `--no-companion` (`DITING_COMPANION=0`) for relay egress and handle naive presence timestamps safely
When `DITING_COMPANION=0` is set, `CompanionScreen` SHALL NOT issue remote relay requests (`delete_remote_channel` on re-pair/unpair or remote camera activation). `_presence_age_text()` SHALL treat naive ISO timestamps as UTC instead of raising `TypeError`.

#### Scenario: CompanionScreen under --no-companion sends zero remote relay calls
- **WHEN** `DITING_COMPANION=0` and `CompanionScreen` runs `action_repair()`, `action_unpair()`, or `action_toggle_camera()`
- **THEN** no remote relay requests are issued

#### Scenario: Naive ISO presence timestamp does not crash
- **WHEN** `_presence_age_text("2026-06-01T12:00:00", now)` is called with a tz-aware `now`
- **THEN** it returns a formatted relative age string without raising `TypeError`
