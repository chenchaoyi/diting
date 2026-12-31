## ADDED Requirements

### Requirement: Login Auto-start SHALL manage a companion Aqua LaunchAgent for the Menu Bar app without terminating live interactive sessions
Enabling login auto-start (`diting daemon install` or Menu Bar `Auto-start: On`) SHALL write and bootstrap `~/Library/LaunchAgents/dev.ccy.diting.daemon.plist` AND write a companion Aqua LaunchAgent `~/Library/LaunchAgents/dev.ccy.diting.menubar.plist` (`Label: "dev.ccy.diting.menubar"`, `RunAtLoad: true`, `KeepAlive: false`, `LimitLoadToSessionType: "Aqua"`, launching `<diting.app>/Contents/MacOS/diting-app --menubar`), launching the Menu Bar bundle if no live `menubar.lock` holder is already running. Disabling login auto-start interactively (`diting daemon uninstall` or Menu Bar `Auto-start: Off`) SHALL boot out `dev.ccy.diting.daemon` and remove both LaunchAgent plist files without sending `SIGTERM` to an interactive Menu Bar process currently open under the user's cursor, while package uninstall (`Homebrew Cask` `uninstall launchctl` / `zap`) SHALL remove both `dev.ccy.diting.daemon` and `dev.ccy.diting.menubar`.

#### Scenario: Mac reboot with Auto-start enabled launches both headless daemon and Menu Bar icon
- **WHEN** `diting daemon install` has been executed and macOS reboots into a user Aqua login session
- **THEN** both `dev.ccy.diting.daemon.plist` and `dev.ccy.diting.menubar.plist` have `RunAtLoad: true`, restoring both `diting daemon run` and `diting.app --menubar` automatically

#### Scenario: Toggling Auto-start Off inside the Menu Bar keeps the current Menu Bar window alive
- **WHEN** the user clicks `Auto-start: On` inside `diting.app` to disable login auto-start
- **THEN** `dev.ccy.diting.daemon.plist` and `dev.ccy.diting.menubar.plist` are removed so neither starts on next login, while the currently open `diting.app` Menu Bar process continues running until the user explicitly chooses Quit

### Requirement: Menu Bar status indicator SHALL scope unconfirmed-LAN warnings to home networks and surface terminal launcher errors inline
The Menu Bar status-bar dot SHALL NOT enter `.warning` solely due to `unconfirmed_lan_count > 0` when the active scene is `office` or `public`. Report Markdown copy actions SHALL debounce concurrent clicks, checkup Markdown export SHALL label `"low"` confidence findings as `LOW` / `提示` while rendering corroborating finding reasons in popover cards, and `launchInTerminal` SHALL sweep stale `launch-*.command` scripts and surface an inline error notice if the `diting` CLI binary cannot be resolved.

#### Scenario: Office scene with unconfirmed colleague LAN hosts keeps a healthy status-bar dot
- **WHEN** the active daemon snapshot reports `scene == "office"`, `weekly_summary.score == 92`, and `unconfirmed_lan_count == 34`
- **THEN** `dotStateForSnapshot` returns `.runningHealthy` rather than `.warning`
