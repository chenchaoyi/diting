# Proposal: Modularize `diting.tui` package with `BaseListPanel`, auto-scroll, and hidden-panel redraw skip

## Why
`src/diting/tui.py` has grown past 9,200 lines with four nearly identical list panels (`ScanPanel`, `BLEPanel`, `BonjourPanel`, `LANPanel`) duplicating CSS, compose, mount, waiting-state, and click-handling code. Two long-standing UX/performance gaps also live across all four panels:
1. Moving the keyboard cursor (`j`/`k`/`↑`/`↓`) past the bottom or top of a tall scan list never scrolls the `VerticalScroll` viewport to keep the highlighted row visible.
2. Background pollers repaint hidden panels even while another tab is active (`display = False`), wasting layout/render work at 1 Hz.

## What Changes
- Convert `src/diting/tui.py` into a `src/diting/tui/` package while keeping `from diting.tui import ...` 100% backwards-compatible via `src/diting/tui/__init__.py`.
- Extract pure Wi-Fi link scoring, crowding, channel recommendation, and AP grouping into `src/diting/tui/scoring.py` (zero Textual imports).
- Extract `VIEW_CYCLE`, `_ListeningWait`, and a unified `BaseListPanel` into `src/diting/tui/list_panel.py`, subclassed by `ScanPanel`, `BLEPanel`, `BonjourPanel`, and `LANPanel`.
- Add `BaseListPanel.scroll_selection_into_view(selected_key)` using `scroll_to(y=..., animate=False)` guarded by `_last_scrolled_key` so keyboard selection movement keeps the active row in view without hijacking manual scroll on background refreshes.
- Skip hidden list panel redraws (`not panel.display`) in `DitingApp._refresh_{scan,ble,mdns,lan}_panel()`, relying on `action_toggle_view()` to repaint immediately when a tab becomes visible.

## Impact
- `src/diting/tui/` (`__init__.py`, `scoring.py`, `list_panel.py`, `app.py`) replacing `src/diting/tui.py`
- `tests/TESTING.md`, `docs/zh/TESTING.md`, `tests/test_tui_helpers.py`
