## 1. Implementation & Verification

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with notification humanization, macOS drawer deep-link, and ordered `follows_you` place-breadcrumb test coverage.
- [x] 1.2 Add optional `alias`, `device_class`, `upnp_friendly_name` (`lan_host_*`) and `trust_key` (`ble_device_seen`) to `_schema_spec.py`, `events.py`, `event_log.py`, and `capture.py`, and regenerate `companion-protocol`.
- [x] 1.3 Humanize `_watchdog.py`, `insights.py`, `companion/push_summary.py`, `i18n.py` (EN + ZH), and `relay/src/apns.js`, and enrich `threats.py` `follows_you` with ordered `places` + `trust_key` + device label.
- [x] 1.4 Extend `StatusAndNotify.swift`, `MenuBarController.swift`, and `MenuBarPopoverView.swift` with `--subtitle`, `--user-info`, `UNUserNotificationCenterDelegate`, and direct drawer deep-link routing.
- [x] 1.5 Add Python, Relay Vitest, Swift XCTest, and `scripts/check_calm_ux.py` class-wide guards; update bilingual docs (`README.md` / `docs/zh/README.md` / `docs/architecture.md` / `docs/zh/architecture.md`) and pass full `make check`.
