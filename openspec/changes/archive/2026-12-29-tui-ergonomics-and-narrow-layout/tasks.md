# Tasks: TUI Ergonomics, Narrow-Terminal Layout, and Events/Detail Modal Fixes

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with Wave 3 coverage entries.
- [x] Implement responsive `-short-screen` layout, `BaseListPanel` `min-height: 5`, non-wrapping table rows (`no_wrap=True, overflow="crop"`), and ultra-compact `GroupedFooter` tier (`width < 100`).
- [x] Disambiguate duplicate redacted Wi-Fi scan row keys across `formatters.py`, `panels.py`, and `app.py`.
- [x] Upgrade `EventsScreen` and `event_formatters.py` with key `8` (`insights`), explicit footer key legend, `NetworkChangeEvent` rendering, and filter persistence on `DitingApp`.
- [x] Fix detail modal scroll reset, `WifiDetailScreen` live `_latest_scan` refresh, case-insensitive Bonjour `by-host` grouping + name ellipsis, Bonjour `via {trace}` / TXT label localization, and Help/Basics modal tunables & narrow dividers (with full EN/ZH `i18n.py` parity).
- [x] Add `tests/test_tui_ergonomics_wave3.py`, run mutation sanity checks, and pass `make check`, ZH `pytest`, and regression snapshots.
