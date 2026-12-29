## ADDED Requirements

### Requirement: TUI SHALL survive network changes, update compact layout on resize, drain transitions while paused, and handle view-local rescan and event strips cleanly
`DitingApp._fire_network_change()` SHALL read `self._familiarity_store` (never nonexistent `_familiarity`), append `NetworkChangeEvent` to `EventsPanel`, and be error-isolated inside `_consume_latency_events()`. `DitingApp` SHALL override `_on_resize()` to update `-short-screen` on `self.screen_stack[0]`. While paused (`self._paused`), BLE/mDNS/LAN consumers SHALL drain and discard pending transitions (backed by bounded `deque(maxlen=2000)` queues in each poller). Pressing `r` on the Bonjour view SHALL trigger `send_meta_query()` with feedback rather than rescanning Wi-Fi, and pressing `r` on LAN SHALL not fall through to Wi-Fi while the LAN poller initializes. `_link_target_text("WAN", ...)` SHALL render `t("WAN unreachable")` without duplicating `"WAN "`. `_channel_hint()` SHALL match AP presence within the requested band. `BonjourDetailScreen.sync_to_app_selection()` SHALL refresh `_latest_mdns`, `_latest_ble`, and `_latest_connection`. `LANProbeConsentScreen._refresh_footer()` SHALL reschedule if invoked before the cooldown elapses. `EventsPanel` SHALL cap its retained strip to 200 rows and preserve scroll position when scrolled up during out-of-order inserts.

#### Scenario: Network change with active BLE devices updates ThreatEngine and EventsPanel without error
- **WHEN** `DitingApp._fire_network_change()` runs while `_latest_ble` is populated and `_familiarity_store` is attached
- **THEN** active BLE payloads are classified via `_familiarity_store` and delivered to `ThreatEngine`, `NetworkChangeEvent` is written to `EventsPanel`, and no `AttributeError` is raised

#### Scenario: Terminal resize toggles -short-screen on the root screen
- **WHEN** the terminal resizes across the 38-row threshold
- **THEN** `self.screen_stack[0]` updates `-short-screen` accordingly

#### Scenario: WAN outage renders a single WAN unreachable label
- **WHEN** `_link_target_text("WAN", agg)` formats a 100% loss aggregate with `rtt_ms=None`
- **THEN** the rendered text is `WAN unreachable` (or `WAN 不可达` in ZH), never `WAN WAN unreachable`
