# macos-helper Specification Delta

## ADDED Requirements

### Requirement: Unified diting.app Menu Bar and TCC onboarding window SHALL support repeated setup opens and truthful stopped-daemon state
`HelperAppDelegate.presentOnboardingWindow()` SHALL advance cleanly through Location, Bluetooth, and Notifications on repeated opens within a long-lived `diting.app` Menu Bar process (guarding its auto-close timer by window generation), `MenuBarController` SHALL suppress stale radio/inventory rows when `diting daemon` is stopped and read pairing/camera toggles directly from `diting-companion.json`, and TUI startup permission recovery SHALL invoke `diting.app` with `-n --args --setup` so an active Menu Bar process still presents the onboarding window.

#### Scenario: Re-opening Permissions Setup from Menu Bar advances past settled Location TCC
- **WHEN** the user opens "Permissions Setup…" in `diting.app` a second time after Location authorization is already settled
- **THEN** the onboarding window immediately advances through Bluetooth and Notifications without hanging at Step `1/3`
