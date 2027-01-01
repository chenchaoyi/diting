## ADDED Requirements

### Requirement: Live TUI launch SHALL pre-seed the events ring from recent daemon event history
When `diting` launches the interactive TUI in live mode and `~/.diting/logs/daemon-events.jsonl` contains recent canonical events, the TUI SHALL pre-seed its in-memory `EventRing` with bounded recent high-signal events in chronological order so opening the Events view (`e`) reflects recent background daemon activity immediately.

#### Scenario: Opening Events modal right after launching TUI
- **WHEN** `diting daemon` has recorded recent roam and LAN host transitions in `daemon-events.jsonl` and the user launches `diting` TUI and presses `e`
- **THEN** those recent daemon events appear immediately in the Events modal prior to new live-session events
