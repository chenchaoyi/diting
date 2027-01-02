# anomaly-watchdog Specification

## Purpose
macOS Notification Centre alerting and per-event silence/cooldown throttling for high-confidence wireless anomalies.

## Requirements

### Requirement: `--notify` SHALL raise a macOS Notification Centre alert for every anomaly event type
With `--notify` set on either `diting monitor` or the default TUI subcommand `diting`, the running process SHALL raise a macOS Notification Centre alert for each of the three anomaly event types — `rf_stir`, `latency_spike`, `loss_burst` — subject to the per-event severity gate and the silence-window debounce defined in subsequent Requirements. The JSONL event stream (emitted by `monitor` to stdout / `--out`, or by the TUI when `--log` is set) SHALL NOT be filtered by the watchdog; only the OS-notification side-effect is debounced. Both entry points SHALL use the same shared watchdog module so behaviour is identical from the user's perspective.

The notification SHALL be dispatched via the `diting-tianer notify` subcommand of the installed helper bundle (not via `osascript`). This ensures the notification carries the diting logo (the bundle's icon) and a stable bundle identity in Notification Centre. If the helper binary cannot be resolved (e.g. the helper bundle is missing or the bundled scan path is broken), the watchdog SHALL silently skip the notification — no fallback to `osascript`, no error propagated into the TUI.

#### Scenario: monitor — latency spike triggers a notification
- **WHEN** the user runs `diting monitor --notify` and a `latency_spike` event fires (gateway probe RTT crosses both the multiplier and absolute thresholds)
- **THEN** the watchdog invokes `<helper-bin> notify --title diting --body "<message>"` with the notification template body (e.g. `Latency spike on gateway:192.168.1.1: 240.5 ms`)
- **AND** macOS Notification Centre shows the alert with the diting-logo icon
- **AND** the same event is emitted as one JSONL line on stdout / `--out` regardless of whether `--notify` is set

#### Scenario: monitor — loss burst triggers a notification
- **WHEN** the user runs `diting monitor --notify` and a `loss_burst` event fires (3 of 5 recent probes lost)
- **THEN** the watchdog invokes the helper `notify` subcommand with a body composed by the notification template (e.g. `Loss burst on WAN:1.1.1.1: 60.0%`)

#### Scenario: TUI — same event types notify with same semantics
- **WHEN** the user runs `diting --notify` (default TUI subcommand) and any of the three anomaly event types fires
- **THEN** the watchdog invokes the helper `notify` subcommand with the same body the headless monitor would have produced, gated by the same severity rules and silence window
- **AND** the TUI's EventsPanel + EventRing keep rendering the event live, independent of the notification

#### Scenario: `--notify` not set means no OS notification
- **WHEN** the user runs `diting monitor` (no `--notify`) OR `diting` (no flag)
- **THEN** NO helper `notify` invocation occurs for any event type
- **AND** the JSONL / TUI event streams are unchanged

#### Scenario: Helper binary unavailable
- **WHEN** `--notify` is set and an event fires, but `macos_helper.resolve_helper_binary()` returns `None`
- **THEN** the watchdog logs nothing and emits nothing — the notification is silently skipped
- **AND** the JSONL event stream is unaffected

### Requirement: `rf_stir` notifications SHALL gate on a configurable confidence threshold
The `rf_stir` notification SHALL fire only when the event's `confidence` field meets or exceeds the threshold configured by the `DITING_NOTIFY_STIR_CONFIDENCE` environment variable, which SHALL accept exactly three values: `high` (default — only high-confidence stirs notify), `medium` (medium- and high-confidence notify), `all` (every stir notifies regardless of confidence). Invalid values SHALL print a one-line warning to stderr and fall back to `high`.

`latency_spike` and `loss_burst` events do not carry a `confidence` field and are NOT subject to this gate.

#### Scenario: default high-confidence gate
- **WHEN** `DITING_NOTIFY_STIR_CONFIDENCE` is unset and a `medium`-confidence `rf_stir` event fires
- **THEN** NO notification is raised (gated out)
- **AND** the JSONL event line is still emitted

#### Scenario: loosened gate
- **WHEN** `DITING_NOTIFY_STIR_CONFIDENCE=medium` and a `medium`-confidence `rf_stir` event fires
- **THEN** a notification IS raised

#### Scenario: invalid value falls back
- **WHEN** `DITING_NOTIFY_STIR_CONFIDENCE=mid` (typo)
- **THEN** stderr prints a one-line warning naming the offending value and the fallback default (`high`)
- **AND** the watchdog continues with the default behaviour (high-confidence-only)

### Requirement: Notifications SHALL be debounced by a per-(event-type, target) silence window
After a notification fires for a given `(event_type, target)` pair, no further notification for the SAME pair SHALL fire until the silence-window duration has elapsed. The silence window is configurable via the `DITING_NOTIFY_SILENCE_S` environment variable (integer seconds, clamped to `3 ≤ N ≤ 3600`); the default is `60` seconds. Invalid values SHALL print a one-line warning to stderr and fall back to the default. The silence window SHALL NOT affect the JSONL event stream — only the notification side-effect is debounced. The silence window state SHALL NOT persist across process restarts.

#### Scenario: rapid duplicate stir notifications are suppressed
- **WHEN** two `rf_stir` events with `location=AS11-2_4` fire 20 seconds apart and the silence window default (60 s) applies
- **THEN** the FIRST event raises a notification
- **AND** the SECOND event does NOT raise a notification (within the silence window)
- **AND** both events are still emitted to the JSONL stream

#### Scenario: silence window clears
- **WHEN** the second `rf_stir` event at `location=AS11-2_4` fires 61 seconds after the first
- **THEN** the second event DOES raise a notification (silence window elapsed)

#### Scenario: parallel anomaly classes have independent silence clocks
- **WHEN** an `rf_stir` at `AS11-2_4` fires and 10 seconds later a `latency_spike` at `gateway:192.168.1.1` fires
- **THEN** BOTH events raise notifications — the silence clock on `(rf_stir, AS11-2_4)` does NOT silence `(latency_spike, gateway:192.168.1.1)`

#### Scenario: out-of-range silence value falls back
- **WHEN** `DITING_NOTIFY_SILENCE_S=1` (below the 3-second floor)
- **THEN** stderr prints a one-line warning and the watchdog uses the default `60`

#### Scenario: silence state resets on process restart
- **WHEN** the user kills and restarts `diting monitor --notify` while a silence window is active for `(rf_stir, AS11-2_4)`
- **THEN** the very next `rf_stir` for `AS11-2_4` raises a notification (in-memory state was lost on restart, which is intentional — first notification per active anomaly class after restart is desirable)

### Requirement: `--notify` SHALL raise a notification for note/warn insight events
With `--notify` set, the watchdog SHALL raise a macOS Notification Centre alert
for `insight` events whose `severity` is `note`, `warn`, or `critical`, using
the synthesized human one-liner as the body, subject to the same per-(type,
target) silence window as the anomaly types — keyed by the insight `code` so
distinct insights debounce independently. `info`-severity insights SHALL NOT
notify (they remain log + TUI only). `critical` insights are the threat tier and
always notify. As with the anomaly types, a missing helper binary SHALL be a
silent skip, and the JSONL / TUI event streams SHALL NOT be filtered by the
watchdog.

#### Scenario: A warn insight notifies
- **WHEN** `--notify` is set and a `warn`-severity insight (e.g. `repeated_disassociates`) fires
- **THEN** the watchdog invokes the helper `notify` subcommand with the insight's one-line summary as the body

#### Scenario: A critical threat notifies
- **WHEN** `--notify` is set and a `critical`-severity threat (e.g. `evil_twin`) fires
- **THEN** the watchdog invokes the helper `notify` subcommand with the threat's one-line summary as the body

#### Scenario: An info insight does not notify
- **WHEN** `--notify` is set and an `info`-severity insight (e.g. `band_steering`) fires
- **THEN** no helper `notify` invocation occurs for it
- **AND** the insight is still written to the JSONL log and the TUI Events ring

#### Scenario: Distinct insight codes debounce independently
- **WHEN** two insights with different `code`s fire within one silence window
- **THEN** both notify (the silence window is keyed per insight code)

### Requirement: Notification policy SHALL default to calm high-signal alerts with shared persistent preferences
Desktop local banners and companion APNs pushes SHALL share persistent `0600` `NotificationPrefs` defaulting to `mode="important"`, `desktop_banners=false` in background daemon mode, `mobile_push=true`, and `cooldown_s=900`, keeping routine `link_state`, single-sample `latency_spike`, `note`/`info` insights, `rf_stir`, non-`home` `lan_host_seen`, and `camera_session` audits silent by default.

#### Scenario: Routine link reconnect and single latency spike do not ring audible alerts in important mode
- **WHEN** `NotificationPrefs` is in default `important` mode and `link_state(associated)`, `latency_spike`, `insight(code="latency_without_loss")`, or `insight(code="camera_session")` occurs
- **THEN** neither an audible macOS local notification nor a non-silent APNs push is emitted, while companion events still sync silently with `X-Diting-Silent: 1`

### Requirement: Notifications and push summaries SHALL use plain-language conclusions without raw probe IPs or protocol jargon
Desktop local notifications (`_watchdog.py`), insight summaries (`insights.py`), companion push summaries (`push_summary.py`), and Relay fallback doorbells (`relay/src/apns.js`) SHALL translate network targets (`wan` / `router`), wireless threat codes (`evil_twin`, `deauth_storm`, `security_downgrade`, `follows_you`, `latency_without_loss`, `band_steering`), and LAN/BLE device labels into plain-language EN/ZH copy without exposing raw probe/gateway IPv4 addresses, raw BSSID hex, or untranslated protocol jargon.

#### Scenario: WAN packet loss and unfamiliar LAN device omit raw probe and host IPs
- **WHEN** a `loss_burst` (`target="wan", target_ip="223.5.5.5"`) or an unnamed randomized-MAC `lan_host_seen` event is formatted for desktop notification or companion push summary in English or Chinese
- **THEN** the rendered title, subtitle, and body describe the Internet connection or friendly device identity without exposing `223.5.5.5` or raw IPv4/MAC fallback strings

### Requirement: Clicking a macOS notification banner SHALL open the matching Menu Bar drawer
`diting.app` SHALL attach structured `userInfo` routing metadata when posting `UNNotificationRequest`s and handle notification activation via `UNUserNotificationCenterDelegate` by opening the Menu Bar popover directly to `Device Review`, `Security Checkup`, or `Activity & Outage Log`.

#### Scenario: Clicking a security or new-device macOS banner opens the corresponding drawer
- **WHEN** a user clicks a macOS notification posted for a new home Wi-Fi device or a security insight
- **THEN** `diting.app` opens the Menu Bar popover and activates the `Device Review` or `Security Checkup` drawer respectively
