# Proposal — End-to-End Notification Controls, Calm Monochrome Hierarchy & Human-First To-Do UX

## Why

20+ hours of real-world desktop, Menu Bar, and iOS companion operation exposed four systemic product and engineering issues:
1. **Uncontrollable notification flood across Mac and iPhone**: `diting daemon` hardcodes `notify=True` with no off-switch, while `PushPolicy` and `_watchdog` ring audible banners/APNs pushes on routine `link_state` reconnects, single-sample `latency_spike` (>200 ms) followed by duplicate `latency_without_loss` `note` insights (217 in 20h), `rf_stir` desk movement, `lan_host_seen` in `office`/`public`, self-initiated `camera_session` audits, dual-band WPA3/WPA2 `security_downgrade` switches, and 2-location personal-gear `follows_you`. Worse, mobile `NotificationPrefs` never sync upstream to the Mac or Relay, so iOS `UNNotificationServiceExtension` still delivers every "disabled" category to Notification Center.
2. **Rainbow pill soup & AI-dashboard visual overload**: `MenuBarPopoverView.swift` and `diting-mobile` wrap routine metadata (SSIDs, latencies, roles, `Random MAC`, `Auto-start: On`, `[LAN]`, `[Mac]`, `/100 [D]` grades) in 20+ competing neon pills, ALL-CAPS micro-labels, and multi-color numbers even when everything is healthy.
3. **Cryptic telemetry without human meaning or next steps**: History leaks raw enum codes (`latency_without_loss · info`), misclassifies jitter under `security`, drowns out real events with single-ping spikes, drops `first_time` arrivals due to checking `familiarity == "new"`, and tells GUI users to run terminal commands; 7-day scoring treats 1–2 hour laptop commutes (`target="wifi", cause="disassociated"`) as Wi-Fi outages (`59 D`); Checkup cries wolf on confirmed own home cameras and raw router strings (`risky gateway ports open: 23 (Telnet)`); `launchd` daemon boots in English on Chinese Macs (`AppleLanguages` ignored).
4. **Missing automated calm-UX & copy workflow gates**: `check-design.sh` checks file parity and manifest hashes without guarding against badge proliferation, ALL-CAPS/plumbing leaks, raw enum leaks, or untranslated notification strings.

## What Changes

- **End-to-End Notification Preferences & Upstream Enforcement (`diting notify`, `NotificationPrefs`, `notifications.configure`, Relay `push_devices.prefs_json`)**:
  - Adds `0o600` `~/.config/diting/notifications.json` (`mode: off | threats_only | important | all`, default `important`; `desktop_banners: false` by default for background daemon; `mobile_push: true`; `cooldown_s: 900`; `categories`; `snooze_until`; `quiet_hours`), hot-reloaded by both `_watchdog` and `PushPolicy`.
  - Demotes `link_state`, `latency_spike`, `loss_burst` (short blips), `rf_stir` (unless `rf` category opted in), `camera_session` audits, and `info`/`note` insights to silent sync (`X-Diting-Silent: 1`) by default; restricts new-device pushes to `home` scene (`>60s` warmup + burst coalescing); hardens `threats.py` (`security_downgrade` per-BSSID/open-drop, `evil_twin` confirmed-BSSID exclusion, `follows_you` confirmed/3-epoch guard).
  - Adds `diting notify` CLI verb, inline Menu Bar alert mode/snooze control, sealed `notifications.configure` protocol v4 command + `desktop_status.notification_prefs`, and blind Relay `0007_push_prefs.sql` (`prefs_json` coarse filter, channel-scoped `apns-collapse-id`, and per-channel non-critical push rate-limiting).
- **Real-Environment Data & Daemon Fixes**:
  - Filters `> 300s` laptop commute/away `wifi` `disassociated` intervals from 7-day outage scoring and aligns `daemon-status.json` `recent_outages`.
  - Fixes `history_log.py` (`familiarity == "first_time"`, `network` vs `security` bucketing, spike suppression unless `--verbose`, localized plain-language summaries & GUI-ready next steps), `i18n.py` macOS `AppleLanguages` detection + `launchd` `DITING_LANG` persistence + bootstrap retry, `CaptureEngine` daemon lock yield, non-destructive Menu Bar `Launch at login` toggle, and Checkup known-camera distinction + structured router remediation.
- **Monochrome-First Menu Bar Redesign (`diting.app`)**:
  - Replaces rainbow pills, 3 neon KPI cards, `/100` grade chips, ALL-CAPS labels, `pid`/`ch:` plumbing, and duplicate unconfirmed lists with an Apple-native monochrome hierarchy: 1 status dot, 1 plain-language verdict + To-Do sentence, quiet inline metrics (`Signal · Router · Internet · N devices`), calm Home Baseline onboarding (`Trust current home devices`), plain 7-day uptime narrative, and inline Alert Controls.
- **Documentation & Automated Calm-UX Workflow Gate (`scripts/check_calm_ux.py`)**:
  - Updates `docs/design/diting-design/README.md`, `AGENTS.md`, `README.md`, `docs/architecture.md`, `docs/workflow.md` (and `docs/zh/*` mirrors), and adds `scripts/check_calm_ux.py` into `scripts/check-design.sh`.

## Surfaces

- **CLI**: Adds `diting notify` (19 canonical verbs), updates `diting history` (`--verbose` for raw spikes, fixed `first_time` & categories), `diting outages` / `diting report` (commute `wifi` disassociation filtering), and `diting checkup` (known-camera distinction + router Telnet/port remediation).
- **TUI**: Shares `NotificationPrefs` (`--notify` explicit opt-in preserved) and pre-seeds cleaner high-signal daemon history.
- **Daemon**: Defaults `desktop_banners=False` unless enabled in `NotificationPrefs`, honours `AppleLanguages` & `DITING_LANG` in `launchd`, retries `launchctl bootstrap`, yields `CaptureEngine` when daemon holds lock, and syncs `notification_prefs` via `desktop_status` & `notifications.configure`.
- **Menu Bar**: Monochrome-first calm layout with plain-language verdict + To-Do, Home Baseline flow, inline Alert Controls (`Important` / `Security only` / `Pause 1h` / `Off` + `Launch at login`), and non-destructive login-item toggle.
- **Relay**: Migration `0007_push_prefs.sql` adds `prefs_json` + `last_push_at` to `push_devices` for immediate zero-PII upstream APNs suppression, channel-prefixed `apns-collapse-id` (including non-critical insights), and non-critical rate limiting.
- **Mobile**: Paired with `diting-mobile` change `calm-ux-and-notification-controls` (re-vendors `companion-protocol`, syncs `notifications.configure` + Relay APNs `prefs`, adds Inbox alert-settings button, fixes NSE silent types & APNs sandbox detection, and de-pills all 4 pillars with human-first explanations & To-Dos).

## Non-goals

- Dropping background timeline telemetry: muted or non-urgent events still sync silently (`X-Diting-Silent: 1`) so 7-day reports and history logs remain complete without interrupting the user.
