# Tasks

- [x] 1. Propose OpenSpec delta spec for `tui-shell`
- [x] 2. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with PR 3A test entries
- [x] 3. Extract `src/diting/tui/scoring.py` (pure Wi-Fi scoring/channel recommendation/grouping) and `src/diting/tui/list_panel.py` (`BaseListPanel` + `scroll_selection_into_view`)
- [x] 4. Move remaining TUI widgets and `DitingApp` into `src/diting/tui/app.py`, subclass `ScanPanel`/`BLEPanel`/`BonjourPanel`/`LANPanel` from `BaseListPanel`, skip hidden panel redraws, and re-export from `src/diting/tui/__init__.py`
- [x] 5. Add unit/smoke tests for `BaseListPanel` auto-scroll, hidden-panel redraw skip, and Textual-free `scoring.py`, archive OpenSpec change, and pass full `make check`
