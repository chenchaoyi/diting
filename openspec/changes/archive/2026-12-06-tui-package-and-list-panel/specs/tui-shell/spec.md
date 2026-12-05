## ADDED Requirements

### Requirement: Unified list-panel keyboard auto-scroll and hidden-panel redraw skip
All four tabbed list panels (`ScanPanel`, `BLEPanel`, `BonjourPanel`, `LANPanel`) SHALL inherit from `BaseListPanel`, automatically scrolling the viewport (`scroll_to(y=..., animate=False)`) whenever keyboard navigation moves the highlighted row outside the visible window without resetting manual scroll on unchanged background refreshes. Hidden list panels (`display == False`) SHALL skip `Static.update()` redraws during background polling and repaint immediately upon becoming visible.

#### Scenario: Keyboard selection follows highlight across viewport edge
- **WHEN** the selection key on a `BaseListPanel` moves to a row below or above the current scroll window
- **THEN** `scroll_selection_into_view()` calls `scroll_to(y=..., animate=False)` to bring that row into view, and a subsequent refresh with the same selection key does not call `scroll_to` again

#### Scenario: Hidden panel skips redraw while another view is active
- **WHEN** `_refresh_scan_panel()` / `_refresh_ble_panel()` / `_refresh_mdns_panel()` / `_refresh_lan_panel()` runs while the target panel has `display == False`
- **THEN** the panel skips its `update_*` redraw until switched into view
