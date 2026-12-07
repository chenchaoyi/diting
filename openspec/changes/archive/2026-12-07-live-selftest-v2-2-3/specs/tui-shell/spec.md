## ADDED Requirements

### Requirement: Connection panel spacing, conditional Tx/Max footnote, and chronological BLE event grouping

The TUI SHALL keep visible whitespace between labels and values in `ConnectionPanel`, hide the Tx/Max divergence footnote when the Max value itself is hidden, prevent backwards timestamps in collapsed BLE event runs, and keep launch-window BLE devices folded cleanly without splitting across bonded peripherals.

#### Scenario: `IP / Router` label does not collide with IPv4 text
- **WHEN** `ConnectionPanel` renders an IPv4 address and router IP in English
- **THEN** at least two space cells separate `IP / Router` from the IPv4 address

#### Scenario: Divergence footnote is suppressed when Max is hidden
- **WHEN** `Connection.tx_rate_mbps > Connection.max_link_speed_mbps` so Max is omitted from the `Tx / Max` row
- **THEN** `ConnectionPanel` does not render the `* Tx and Max use different CoreWLAN APIs and may diverge.` footnote

#### Scenario: Run-length-encoded BLE events never render backwards timestamps
- **WHEN** consecutive `BLEDeviceSeenEvent`s arrive with out-of-order `first_seen` timestamps
- **THEN** `_group_consecutive_ble_seen` selects the minimum timestamp as earliest and maximum timestamp as latest, and omits `→ HH:MM:SS` when both fall in the same second

#### Scenario: BLE diagnostics `Closest` surfaces decoded class/type for unnamed devices
- **WHEN** the closest advertising BLE device has `name=None`, `vendor="Apple, Inc."`, and `device_class="iPhone"`
- **THEN** `_ble_closest_line` displays `iPhone (Apple, Inc.)` rather than bare `Apple, Inc.`
