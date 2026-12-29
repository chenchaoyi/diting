# Design: TUI Ergonomics & Narrow-Terminal Layout

## Responsive Height Strategy (`80x24`+)
- `ConnectionPanel` drops rigid `min-height: 16` to `min-height: 3` (on standard `>= 38`-row terminals, `height: auto` still renders all 14+ connection lines cleanly).
- `BaseListPanel` sets `min-height: 5` so the primary Nearby table never collapses to zero rows.
- `DitingApp` toggles CSS class `-short-screen` on `self.screen` in `on_mount` and `on_resize` whenever `size.height < 38`. Under `Screen.-short-screen`, `ConnectionPanel` caps at `max-height: 6` (with `overflow-y: auto`), `EnvironmentPanel` caps at `min-height: 3; max-height: 4`, and `EventsPanel` shrinks to `height: 4`, leaving at least 5 rows for `BaseListPanel` at `80x24`.

## Non-Wrapping Table Rows & Ultra-Compact Footer
- All header, group, section, and row `Text` builders in `src/diting/tui/formatters.py` set `no_wrap=True, overflow="crop"`, preserving `.plain` text while guaranteeing 1 visual line per logical row in `VerticalScroll` for accurate click-to-row mapping.
- `GroupedFooter.refresh_layout()` adds an ultra-compact tier for `0 < width < 100` using compact key badges (`q` `p` `│` `r` `s` `n→<V>` `z` `│` `m` `k` `?` `b`) so `? Help` remains visible inside 80 columns in both EN and ZH.

## Disambiguated Redacted Wi-Fi Row Keys
- `_scan_row_keys(rows)` assigns each row `_scan_row_key(r)` and appends `#2`, `#3`, ... only when duplicates occur in the ordered list. Both `ScanPanel.update_scan()` and `DitingApp._wifi_ordered_keys()` / `_wifi_lookup()` share the exact same ordering helper so click, highlight, and `↑`/`↓` stepping stay 1:1.

## Events & Detail Modal Consistency
- `EventsScreen` accepts `initial_filter: str = "all"`, adds key `8` for `insights` (`InsightEvent`), updates `self.app._events_filter`, renders `NetworkChangeEvent` via `[NET]`, and displays an explicit inline filter key legend in its pinned footer.
- All four detail modals (`BLEDetailScreen`, `WifiDetailScreen`, `BonjourDetailScreen`, `LANDetailScreen`) reset their `VerticalScroll` container to `y=0` in `sync_to_app_selection()`. `WifiDetailScreen` also refreshes `self._latest_scan`.
- `_bonjour_group_hosts` normalizes keys with `.lower()` (preserving canonical first-seen display casing). `BonjourDetailScreen` passes `via {trace}` and decoded TXT labels through `t()`.
