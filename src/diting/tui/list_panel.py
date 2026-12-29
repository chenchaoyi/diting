"""Shared base class and waiting-state animation for the four TUI list panels.

Unifies `ScanPanel`, `BLEPanel`, `BonjourPanel`, and `LANPanel` onto
`BaseListPanel`: shared CSS, compose/mount lifecycle, mouse click-to-select,
waiting-state listening mark, and keyboard selection auto-scrolling via
`scroll_selection_into_view()`.
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import Static

from ..i18n import t

# ---------- view-mode display ----------

VIEW_CYCLE: tuple[str, ...] = ("wifi", "ble", "mdns", "lan")

_VIEW_DISPLAY_NAMES: dict[str, str] = {
    "wifi": "Wi-Fi",
    "ble": "BLE",
    "mdns": "Bonjour",
    "lan": "LAN",
}


def _view_display_name(mode: str) -> str:
    """Map an internal view-mode token to its user-facing name."""
    return _VIEW_DISPLAY_NAMES.get(mode, mode)


def _view_tabs_border_title(active: str) -> str:
    """Compose the always-visible tab indicator that lives in the
    third-slot panel's `border_title`."""
    parts: list[str] = []
    for mode in VIEW_CYCLE:
        label = _view_display_name(mode)
        if mode == active:
            parts.append(f"[bold cyan]{label}[/]")
        else:
            parts.append(f"[dim]{label}[/]")
    return "  ·  ".join(parts)


# ---------- listening mark (animated waiting state) ----------

_LOGO_MARK_ART = "  █      \n█▀██████▄\n▀██▀▀▀▀██"

_WAIT_FRAMES = 5      # frame 0 = rest (no pulse), then 4 travelling positions
_WAIT_TICK_S = 0.6    # <= 2 Hz repaint of one small Static — negligible


def _listening_mark(tick: int, caption: str) -> Text:
    """One frame of the waiting-state mark (pure `(tick, caption) -> Text`)."""
    rows = _LOGO_MARK_ART.split("\n")
    phase = tick % _WAIT_FRAMES
    antenna = list(rows[0].ljust(9))
    if phase:
        antenna[3 + phase] = "·"
    out = Text()
    out.append("".join(antenna).rstrip(), style="bold #fea62b")
    out.append("\n")
    out.append(rows[1], style="bold #fea62b")
    out.append("\n")
    out.append(rows[2], style="bold #fea62b")
    out.append("\n")
    out.append(caption, style="dim italic")
    return out


class _ListeningWait:
    """Waiting-state animation shared by the four list panels."""

    _WAIT_BODY_ID: str

    def _init_listening_wait(self) -> None:
        self._wait_tick = 0
        self._wait_caption: str | None = None
        self._wait_timer = self.set_interval(
            _WAIT_TICK_S, self._advance_listening_wait, pause=True,
        )

    def _show_listening_wait(self, caption: str) -> None:
        self._wait_caption = caption
        self._wait_tick = 0
        try:
            self.query_one(self._WAIT_BODY_ID, Static).update(
                _listening_mark(0, caption)
            )
        except NoMatches:
            return
        timer = getattr(self, "_wait_timer", None)
        if timer is not None and self.display:
            timer.resume()

    def _clear_listening_wait(self) -> None:
        self._wait_caption = None
        timer = getattr(self, "_wait_timer", None)
        if timer is not None:
            timer.pause()

    def _advance_listening_wait(self) -> None:
        if self._wait_caption is None or not self.display:
            return
        if getattr(self.app, "_paused", False):
            return  # frame-freeze: nothing is sweeping while paused
        self._wait_tick += 1
        try:
            self.query_one(self._WAIT_BODY_ID, Static).update(
                _listening_mark(self._wait_tick, self._wait_caption)
            )
        except NoMatches:
            pass

    def on_hide(self) -> None:
        timer = getattr(self, "_wait_timer", None)
        if timer is not None:
            timer.pause()

    def on_show(self) -> None:
        timer = getattr(self, "_wait_timer", None)
        if timer is not None and self._wait_caption is not None:
            timer.resume()


class BaseListPanel(_ListeningWait, VerticalScroll):
    """Unified base class for `ScanPanel`, `BLEPanel`, `BonjourPanel`, and `LANPanel`.

    Subclasses set five class attributes:
      - `_VIEW_KEY`: tab token in `VIEW_CYCLE` (`"wifi"` | `"ble"` | `"mdns"` | `"lan"`)
      - `_BODY_ID`: child `Static` widget id without `#` (e.g. `"scan-body"`)
      - `_WAIT_BODY_ID`: CSS selector (`"#" + _BODY_ID`)
      - `_WAIT_CAPTION_KEY`: EN catalog key for initial waiting placeholder
      - `_SUBTITLE_KEY`: EN catalog key for initial `border_subtitle`
      - `_SELECT_CALLBACK`: method name on `self.app` invoked on row click
    """

    ALLOW_MAXIMIZE = True
    _VIEW_KEY: str
    _BODY_ID: str
    _WAIT_BODY_ID: str
    _WAIT_CAPTION_KEY: str
    _SUBTITLE_KEY: str
    _SELECT_CALLBACK: str

    DEFAULT_CSS = """
    BaseListPanel {
        height: 1fr;
        min-height: 5;
        border: heavy $accent;
        padding: 0 1;
    }
    BaseListPanel > Static {
        height: auto;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static(
            Text(t(self._WAIT_CAPTION_KEY), style="dim italic"),
            id=self._BODY_ID,
        )

    def on_mount(self) -> None:
        self.border_title = _view_tabs_border_title(self._VIEW_KEY)
        self.border_subtitle = t(self._SUBTITLE_KEY)
        self._init_listening_wait()
        self._show_listening_wait(t(self._WAIT_CAPTION_KEY))
        self._y_to_key: list[str | None] = []
        self._last_scrolled_key: str | None = None

    def _set_y_map(self, y_map: list[str | None]) -> None:
        """Store the rendered line -> row-key mapping."""
        self._y_to_key = y_map

    def scroll_selection_into_view(self, selected_key: str | None) -> None:
        """Keep the highlighted row inside the VerticalScroll viewport when
        keyboard navigation changes `selected_key`.

        Guarded by `_last_scrolled_key` so periodic 1 Hz background refreshes
        with an unchanged selection never hijack manual mouse scrolling.
        """
        if selected_key is None:
            self._last_scrolled_key = None
            return
        if selected_key == getattr(self, "_last_scrolled_key", None):
            return
        self._last_scrolled_key = selected_key
        y_map = getattr(self, "_y_to_key", None) or []
        try:
            row_y = y_map.index(selected_key)
        except ValueError:
            return
        viewport_h = max(0, self.size.height - 2)
        if viewport_h <= 0:
            return
        cur_y = int(self.scroll_y)
        if row_y < cur_y:
            self.scroll_to(y=row_y, animate=False)
        elif row_y >= cur_y + viewport_h:
            self.scroll_to(y=row_y - viewport_h + 1, animate=False)

    def on_click(self, event) -> None:
        """Translate a mouse click into a row key via `_y_to_key` and
        delegate to the App's `_<view>_set_selected(key, inspect=True)`."""
        try:
            body = self.query_one(self._WAIT_BODY_ID, Static)
        except Exception:
            return
        offset = event.get_content_offset(body)
        if offset is None:
            return
        line = offset.y
        y_map = getattr(self, "_y_to_key", None) or []
        if line < 0 or line >= len(y_map):
            return
        key = y_map[line]
        if key is None:
            return
        app = self.app
        cb = getattr(app, self._SELECT_CALLBACK, None)
        if cb is not None:
            cb(key, inspect=True)
