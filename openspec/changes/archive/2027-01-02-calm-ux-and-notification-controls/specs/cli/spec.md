## ADDED Requirements

### Requirement: `diting notify` CLI SHALL inspect and update persistent notification preferences
The CLI SHALL expose `diting notify` (`status`, `mode`, `snooze`, `desktop`, `mobile`, `cooldown`, `category`, `--json`) to inspect and mutate persistent notification preferences shared by `diting daemon`, `diting.app` Menu Bar, TUI, and companion sync.

#### Scenario: User pauses notifications for 1 hour from CLI
- **WHEN** the user runs `diting notify snooze 1h --json`
- **THEN** the CLI writes `snooze_until` 1 hour ahead into `notifications.json` (`0600`) and prints JSON confirmation with exit code 0
