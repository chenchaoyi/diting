## ADDED Requirements

### Requirement: Menu Bar popover SHALL render a monochrome-first hierarchy with plain-language verdict, next steps, and inline alert controls
`diting.app` Menu Bar SHALL render healthy metrics in neutral monochrome typography without ALL-CAPS chrome or process/channel plumbing, present a plain-language network verdict with actionable next-step guidance, offer one-click Home Baseline onboarding and inline Alert Controls, and toggle login auto-start without terminating an active daemon.

#### Scenario: Healthy home network renders calm verdict and non-destructive login toggle
- **WHEN** `diting.app` Menu Bar renders an associated healthy home Wi-Fi snapshot and the user toggles `Launch at login` off
- **THEN** the popover displays a plain-language healthy verdict with monochrome metrics, inline Alert Controls, and removes the login LaunchAgent plist while keeping the active daemon running
