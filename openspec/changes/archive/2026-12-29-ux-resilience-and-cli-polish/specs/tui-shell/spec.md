# tui-shell Delta Specification

## ADDED Requirements

### Requirement: Footer sort action SHALL be scoped to sortable views and adapt to narrow widths
`GroupedFooter` SHALL only display `s Sort` on views that support sorting (`wifi` and `mdns`), and `DitingApp.check_action` SHALL disable `cycle_sort` on `ble` and `lan`. On narrow viewports (`width < 126`), `GroupedFooter` SHALL use compact spacing so right-hand info bindings remain visible.

#### Scenario: User switches to BLE or LAN view
- **WHEN** the active TUI view is `ble` or `lan`
- **THEN** `GroupedFooter` omits `s Sort` and pressing `s` does not mutate Wi-Fi sort state

### Requirement: Companion modal SHALL require confirmation for destructive actions and honour muted mode
In `CompanionScreen`, pressing `u` (unpair) or `r` (re-pair) once SHALL arm a transient confirmation prompt rather than deleting the remote channel immediately; pressing the same key a second time confirms, and any other key cancels. When `DITING_COMPANION=0`, the presence line SHALL indicate that companion forwarding is muted instead of remaining stuck on `"checking…"`.

#### Scenario: Stray single press of unpair in CompanionScreen
- **WHEN** the user presses `u` once in `CompanionScreen`
- **THEN** the pairing state is preserved and the footer prompts for a second `u` press to confirm

### Requirement: Detail modals SHALL advertise row-stepping and scroll keys
`WifiDetailScreen`, `BLEDetailScreen`, `BonjourDetailScreen`, and `LANDetailScreen` footers SHALL display `↑/↓` row-stepping and `PgUp/PgDn` scrolling hints alongside `Esc / i to close`.

#### Scenario: Opening a detail modal
- **WHEN** any entity detail modal renders its footer
- **THEN** the footer includes both row-stepping (`↑/↓`) and scroll (`PgUp/PgDn`) hints
