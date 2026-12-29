## ADDED Requirements

### Requirement: Live polling refreshes SHALL NOT reset detail-modal scroll position for the same inspected item
`sync_to_app_selection()` across `BLEDetailScreen`, `WifiDetailScreen`, `BonjourDetailScreen`, and `LANDetailScreen` SHALL reset `#*-detail-scroll` to `y=0` ONLY when the inspected row identity changes. Background BLE and LAN snapshot ticks SHALL scope `_sync_open_detail_modal()` to their corresponding modal class. `BLEDetailScreen._section_decoded()` SHALL always leave whitespace between decoded field keys and values.

#### Scenario: Background BLE refresh preserves scroll offset on the same device
- **WHEN** a user scrolls down inside `BLEDetailScreen` and a periodic BLE snapshot refreshes the same device
- **THEN** the modal body updates while keeping `scroll_y` unchanged, and only resets to `y=0` when stepping to a different device
