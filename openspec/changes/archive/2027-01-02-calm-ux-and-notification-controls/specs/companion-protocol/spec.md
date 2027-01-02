## ADDED Requirements

### Requirement: Sealed `notifications.configure` command SHALL synchronize notification preferences end-to-end
The `command` control vocabulary SHALL include `notifications.configure`, allowing a paired mobile client to update the desktop's persistent `0600` notification preferences (`mode`, `desktop_banners`, `mobile_push`, `cooldown_s`, `categories`, `snooze_until`, `quiet_hours`) and receive a `command_ack` plus updated `notification_prefs` in `desktop_status`.

#### Scenario: Mobile updates notification mode to threats_only
- **WHEN** a paired mobile client sends a sealed `notifications.configure` command with `args={"mode": "threats_only"}`
- **THEN** the desktop persists `mode="threats_only"` to `notifications.json` (`0600`), applies it immediately to `PushPolicy` and `_watchdog`, and replies with `command_ack(cmd="notifications.configure", ok=true)`

### Requirement: Blind relay SHALL enforce zero-PII per-device APNs push preferences and channel-scoped collapse IDs
`POST /v1/channel/:id/apns` SHALL accept optional coarse delivery preferences (`enabled`, `critical_only`, `categories`, `cooldown_s`, `quiet_start_min`, `quiet_end_min`, `tz_offset_min`, `paused_until`) stored per `(channel, token)`, skip APNs delivery when suppressed while still storing the sealed envelope, and scope `apns-collapse-id` by channel prefix for all non-critical pushes.

#### Scenario: Disabled category on relay suppresses APNs push while storing envelope
- **WHEN** a mobile device registers APNs `prefs={"enabled": true, "categories": ["security"]}` and the desktop posts a non-critical `lan` envelope
- **THEN** the relay stores the envelope in D1 and broadcasts over WebSocket without sending an APNs alert push to that device
