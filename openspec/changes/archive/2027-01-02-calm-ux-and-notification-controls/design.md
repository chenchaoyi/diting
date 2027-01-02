# Design — End-to-End Notification Controls & Calm Human-First UX

## 1. End-to-End Notification Architecture

1. **Shared `NotificationPrefs` (`src/diting/notify_prefs.py`)**:
   - Stored at `0o600` `~/.config/diting/notifications.json` (respecting `DITING_CONFIG_DIR` / `DITING_STATE_DIR` test overrides) with `st_mtime_ns` hot-reload.
   - Schema:
     - `mode`: `"off" | "threats_only" | "important" | "all"` (default `"important"`).
     - `desktop_banners`: `bool` (default `False` for background daemon; explicit `diting --notify` overrides to `True` for that session).
     - `mobile_push`: `bool` (default `True`).
     - `cooldown_s`: `int` in `[60, 86400]` (default `900` = 15m in `important`, `60` in `all`).
     - `categories`: `{"security": True, "devices": True, "network": True, "rf": False}`.
     - `snooze_until`: ISO-8601 UTC/offset string or `None`.
     - `quiet_hours`: `{"enabled": False, "start_min": 1380, "end_min": 480, "tz_offset_min": 480}`.
2. **Event-to-Alert Mapping**:
   - Always silent (`X-Diting-Silent: 1`, zero desktop banner): `camera_session`, `link_state`, `roam`, `network_change`, `ble_device_seen`, `bonjour_service_seen`, `lan_host_dhcp_rotation`, and `info`-severity insights.
   - `threats_only`: Only `insight` with `severity == "critical"` (verified threats) when `categories.security` is `True`.
   - `important` (default):
     - `critical` threats (`categories.security`),
     - Sustained network drop insights (`loss_observed` when backed by `>= 2` loss bursts or outage `>= 30s`, `repeated_disassociates` while on same SSID; `categories.network`),
     - First-time `lan_host_seen` strictly when `scene == "home"`, `> 60s` after `network_change`, not `at_launch`, and coalesced under a single `"home_new_lan"` silence key per `cooldown_s` (`categories.devices`).
   - `all`: Also permits `latency_spike`, `loss_burst`, `note`/`warn` insights, and `rf_stir` (when `categories.rf` is `True`).
   - Quiet hours & snooze: Suppress all non-critical alerts (`critical` threats bypass quiet hours unless `mode == "off"` or `snooze_until` active).
3. **Blind Relay Coarse Enforcement (`relay/migrations/0007_push_prefs.sql` + `relay/src/index.js`)**:
   - `POST /v1/channel/:id/apns` accepts optional `prefs` object (`enabled`, `critical_only`, `categories`, `cooldown_s`, `quiet_start_min`, `quiet_end_min`, `tz_offset_min`, `paused_until`).
   - In `handleStore`, before calling `sendPush` for each device in `push_devices`, evaluate `shouldDeliverDevicePush(dev.prefs, { category, critical, now })` and enforce a per-device non-critical cooldown/rate-limit (`last_push_at`), plus channel-prefixed `collapseId` (`diting-${channelId.slice(0, 8)}-${category || "insight"}` for non-critical pushes, `undefined` for `critical`).

## 2. Calm Monochrome Hierarchy & Human Copy

- **Menu Bar (`MenuBarPopoverView.swift`)**:
  - Neutral `fgPrimary` / `fgSecondary` / `fgMuted` typography with 1px `Color.white.opacity(0.08)` dividers.
  - Semantic color (`okGreen`, `brandOrange`, `alertRed`) restricted to: (a) single 6pt status dot, (b) degraded metric values or active warning callouts, (c) primary remediation CTA when attention is needed.
  - Top network section synthesizes live RSSI + gateway RTT + WAN RTT/loss into one human sentence (`verdictLine` + `todoLine`), followed by one quiet monochrome metrics line.
  - When `scene == "home"` has `>= 5` active unconfirmed LAN devices and `0` user-confirmed LAN devices, render a calm **Home Baseline** card (`Trust current home devices (N)`) instead of an alarmist unconfirmed warning.
- **Automated Gate (`scripts/check_calm_ux.py`)**:
  - Static check invoked by `scripts/check-design.sh` verifying Menu Bar casing/plumbing/pill budgets, Python `familiarity` enum literals, absence of raw `code · sev` / backticked CLI commands in GUI strings, and `_ZH` coverage for `t("...")` calls.
