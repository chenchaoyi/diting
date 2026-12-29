## ADDED Requirements

### Requirement: The TUI SHALL keep the list panel visible and rows single-line on 80x24 terminals
On terminals shorter than 38 rows (including 80x24), the TUI SHALL apply compact vertical caps to `ConnectionPanel`, `EnvironmentPanel`, and `EventsPanel` while keeping `BaseListPanel` at least 5 rows tall. Table headers and rows across Wi-Fi, BLE, Bonjour, and LAN SHALL render with `no_wrap=True, overflow="crop"` so narrow terminals preserve 1:1 line-to-row click and scroll geometry. `GroupedFooter` SHALL render an ultra-compact tier below 100 columns so `? Help` remains visible at 80 columns. Help and Basics modals SHALL accurately document `DITING_LATENCY_WAN_TARGET`, multi-view `s` sort, and `1–8 / 0` event filters with dividers that do not wrap at 80 columns.

#### Scenario: 80x24 viewport keeps list panel and Help footer visible
- **WHEN** `DitingApp` mounts on an 80x24 terminal
- **THEN** `ScanPanel` has height `>= 5` and `GroupedFooter` fits core bindings including `?` within 80 cells

### Requirement: Detail modals SHALL reset scroll position and refresh live context on arrow-key stepping
When `sync_to_app_selection()` advances `BLEDetailScreen`, `WifiDetailScreen`, `BonjourDetailScreen`, or `LANDetailScreen` to another row, the modal SHALL scroll its body container back to `y=0`, and `WifiDetailScreen` SHALL refresh `_latest_scan` from `app._cached_scan`.

#### Scenario: Stepping to next device resets modal scroll to top
- **WHEN** a user scrolls down inside a detail modal and presses `↓`
- **THEN** the newly displayed device starts scrolled to `y=0`
