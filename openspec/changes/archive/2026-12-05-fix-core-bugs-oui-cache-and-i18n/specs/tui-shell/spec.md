## ADDED Requirements

### Requirement: Default-screen keybindings SHALL be disabled while any modal screen is active
`DitingApp.check_action()` SHALL return `False` for default-screen navigation, inspection, zoom, and modal-launch actions (`select_prev`, `select_next`, `inspect_selected`, `toggle_zoom`, `unzoom`, `reroam`, `toggle_view`, `cycle_sort`, `rescan`, `toggle_pause`, `open_lan_probe_consent`, `show_events`, `show_help`, `show_basics`, `show_companion`) whenever `self.screen is not self.screen_stack[0]`, so `priority=True` bindings never hijack modal scrolling, `Enter` actions, or stack duplicate modals on `i`.

#### Scenario: Pressing i inside a detail modal does not stack another modal
- **WHEN** a detail modal is open on top of the main screen and the user presses `i` or `enter`
- **THEN** `DitingApp.check_action("inspect_selected", ())` returns `False` and no second modal is pushed

#### Scenario: Up and down keys reach an active modal instead of moving main-screen selection
- **WHEN** `HelpScreen`, `BasicsScreen`, or `EventsScreen` is open and the user presses `up` or `down`
- **THEN** `DitingApp.check_action("select_prev", ())` and `check_action("select_next", ())` return `False`, leaving scrolling to the modal

### Requirement: Splash Tier B truncation SHALL be cell-width-aware and Tier A SHALL NOT sleep artificially per step
`_render_narrow_status` SHALL truncate status lines using terminal display cell width (`fit_cells` / `cell_len`) rather than Python `len()`, preventing wide CJK characters from wrapping narrow panes. `_run_tier_a` SHALL advance immediately after each startup step completes rather than sleeping a fixed interval per step.

#### Scenario: Narrow CJK splash line stays within terminal cell width
- **WHEN** Tier B renders a Chinese startup label wider than a 20-column console
- **THEN** the rendered line (excluding `\r`) fits within 20 display cells without wrapping
