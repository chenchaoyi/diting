## ADDED Requirements

### Requirement: Notification policy SHALL default to calm high-signal alerts with shared persistent preferences
Desktop local banners and companion APNs pushes SHALL share persistent `0600` `NotificationPrefs` defaulting to `mode="important"`, `desktop_banners=false` in background daemon mode, `mobile_push=true`, and `cooldown_s=900`, keeping routine `link_state`, single-sample `latency_spike`, `note`/`info` insights, `rf_stir`, non-`home` `lan_host_seen`, and `camera_session` audits silent by default.

#### Scenario: Routine link reconnect and single latency spike do not ring audible alerts in important mode
- **WHEN** `NotificationPrefs` is in default `important` mode and `link_state(associated)`, `latency_spike`, `insight(code="latency_without_loss")`, or `insight(code="camera_session")` occurs
- **THEN** neither an audible macOS local notification nor a non-silent APNs push is emitted, while companion events still sync silently with `X-Diting-Silent: 1`
