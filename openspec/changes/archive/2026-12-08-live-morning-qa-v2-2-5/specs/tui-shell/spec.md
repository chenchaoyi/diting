## ADDED Requirements

### Requirement: Single consolidated session-start census and chronological EventsPanel
`_fold_at_launch_census()` SHALL combine all `at_launch` BLE-seen groups into a single `session start` census row when two or more exist, and `EventsPanel` SHALL render events in non-decreasing timestamp order even when backdated presence-gated BLE events arrive late.

#### Scenario: Interleaved at-launch and mid-session BLE events
- **WHEN** `at_launch=True` BLE events are separated in timestamp order by `at_launch=False` events
- **THEN** `_fold_at_launch_census()` emits exactly one `_CensusFold` summarizing all `at_launch` devices rather than multiple fragmented `session start` rows

### Requirement: Accurate rotating-ID detection, unified Apple vendor, and detail polish
`_looks_like_rotating_id()` SHALL NOT mask vendor-prefixed hardware names such as `BOE_d49e3b416bd9`, `_BLE_VENDOR_DISPLAY` SHALL unify `"Apple Inc."` with `"Apple, Inc."`, `BLEDetailScreen` SHALL localize `type` and `device_class`, LAN diagnostics SHALL render singular `1 host`, and `LANDetailScreen` SHALL omit a redundant `vendor_raw` continuation line when it only adds a trivial corporate suffix to `vendor`.

#### Scenario: Hardware MAC-suffixed name is preserved
- **WHEN** a BLE device advertises `name="BOE_d49e3b416bd9"`
- **THEN** `_looks_like_rotating_id("BOE_d49e3b416bd9")` returns `False` and the TUI renders the real name instead of `(rotating ID)`
