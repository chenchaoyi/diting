## ADDED Requirements

### Requirement: Bonjour by-host selection and inspect consistency
In `by-host` sort mode, the Bonjour panel's row selection, mouse click handling, keyboard navigation, stale-selection pruning, and detail inspect lookup SHALL use the same normalized host keys as `_bonjour_by_host_rows()`, and toggling sort mode SHALL reset any stale selection key from the previous mode.

#### Scenario: Clicking or navigating a Bonjour host row in by-host mode
- **WHEN** the Bonjour panel is in `by-host` mode with a host advertising multiple services
- **THEN** `_bonjour_ordered_keys()` returns the normalized host keys matching rendered rows, `_bonjour_set_selected(host_key)` preserves and highlights that host row, and `_bonjour_lookup(host_key)` resolves its freshest service member for `BonjourDetailScreen`

### Requirement: Companion modal and Wi-Fi join lifecycle safety
`CompanionScreen` SHALL guard concurrent presence polls and unmounted renders, always clear `_camera_busy` on completion or error, dispatch remote channel cleanup via managed app workers, stop companion flush/camera timers when unpaired, and clear the `(joining…)` Wi-Fi detail annotation immediately on successful association.

#### Scenario: Camera toggle finishes after CompanionScreen is dismissed
- **WHEN** `action_toggle_camera()` awaits the helper grant and the user dismisses `CompanionScreen` before it returns
- **THEN** `_camera_busy` is reset in `finally` and `_refresh()` returns without raising `NoMatches`

#### Scenario: Unpairing stops background companion timers
- **WHEN** `_reload_companion()` observes no active pairing (`sink is None`)
- **THEN** `_companion_flush_timer` and `_camera_timer` are stopped and cleared

### Requirement: 6 GHz band classification and CJK cell-width alignment
Band bucketing and channel load scoring SHALL prefer explicit `channel_band` metadata (`6 GHz` -> `6G`) over channel-number heuristics, and all TUI rows with localized or CJK text SHALL size columns using terminal display cells (`fit_cells`, `pad_cells`, `cell_len`).

#### Scenario: 6 GHz AP on overlapping channel number
- **WHEN** a `ScanResult` or `Connection` reports `channel=5, channel_band="6 GHz"`
- **THEN** `_band_bucket()` returns `"6G"`, `_channel_load()` does not mix it with `2.4 GHz` channel 5 APs, and `_scan_line()` displays `6G`
