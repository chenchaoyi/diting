# Proposal: TUI Ergonomics, Narrow-Terminal Layout, and Events/Detail Modal Fixes

## Why
Live and synthetic viewport audits surfaced usability defects on compact terminals and in modal workflows:
1. On 80x24 terminals, fixed `ConnectionPanel` (`min-height: 16`) + `EnvironmentPanel` + `EventsPanel` + header/footer consume all 24 rows, collapsing the main list panel (`BaseListPanel`) to height 0.
2. Table row `Text` objects wrap onto 2 lines below ~118 columns, breaking 1:1 row-index mouse clicks and `scroll_selection_into_view`.
3. `GroupedFooter` still clips right-hand bindings (`? Help`, `b Basics`) at 80 columns.
4. When Location Services are redacted (`bssid is None`), multiple APs on the same channel collide on `#<ch>`, trapping `↓` navigation and double-highlighting rows.
5. `EventsScreen` omits an Insights filter (`8`), lacks an explicit key legend, fails to render `NetworkChangeEvent`, and resets its active filter on reopen.
6. Detail modals do not reset scroll position when stepping with `↑`/`↓`, `WifiDetailScreen.sync_to_app_selection` keeps a stale `_latest_scan`, Bonjour `by-host` grouping is case-sensitive and omits name ellipsis, `BonjourDetailScreen` leaves `via <trace>` and decoded TXT labels untranslated in ZH, and `HelpScreen` documents non-existent `DITING_GATEWAY`/`DITING_WAN` env vars and overflows 80-col footer rules.

## What Changes
- **Responsive short/narrow layout**: Add `-short-screen` responsive CSS rules on `DitingApp` when terminal height `< 38`, lower `ConnectionPanel` min-height, enforce `BaseListPanel` `min-height: 5`, construct all four list tables' headers/rows with `no_wrap=True, overflow="crop"`, and add an ultra-compact `GroupedFooter` tier below 100 columns.
- **Redacted Wi-Fi cursor disambiguation**: Add `_scan_row_keys()` so duplicate redacted `#<ch>` rows get unique sequential suffixes (`#36`, `#36#2`, ...) without breaking single-row `_scan_row_key()`.
- **Events modal UX**: Add key `8` (`insights`) filter, render an inline category key legend in the footer, format `NetworkChangeEvent` visibly via `_format_network_change_event()` (matching `link` + `all`), and persist `_events_filter` on `DitingApp`.
- **Detail & Help modal polish**: Refresh `_latest_scan` in `WifiDetailScreen.sync_to_app_selection()`; reset `#*-detail-scroll` to `y=0` across all 4 detail modals on `sync_to_app_selection()`; case-fold Bonjour `by-host` grouping and add name ellipsis; localize `via {trace}` and `mdns_txt_decoders` labels; replace `DITING_GATEWAY`/`DITING_WAN` with `DITING_LATENCY_WAN_TARGET` and keep Help/Basics divider rules within 80 columns.
