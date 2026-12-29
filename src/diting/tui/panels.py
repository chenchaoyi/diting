"""Main-screen Textual panel widgets, header, and grouped footer for the diting TUI."""

from __future__ import annotations

import bisect
import time
from collections import deque
from datetime import datetime, timezone

from rich.align import Align
from rich.console import Group
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import RichLog, Static

from ..ble import BLEDevice
from ..i18n import pad_cells, t
from ..models import Connection, ScanResult
from ..network import NetworkInventory, cluster_label, lookup_ap_vendor
from ..poller import RoamEvent
from .event_formatters import _event_format_line
from .formatters import (
    _ble_connected_row_line,
    _ble_diagnostic_lines,
    _ble_header_line,
    _ble_row_line,
    _ble_section_header,
    _bonjour_by_host_rows,
    _bonjour_diagnostic_lines,
    _bonjour_header_line,
    _bonjour_row_line,
    _bonjour_row_key,
    _environment_lines,
    _fmt,
    _group_header,
    _header_line,
    _lan_diagnostic_lines,
    _lan_header_line,
    _lan_row_line,
    _normalize_bonjour_host,
    _rssi_text,
    _scan_line,
    _scan_row_keys,
    _signal_bar,
    _tx_max_row_value,
)
from .list_panel import (
    BaseListPanel,
    VIEW_CYCLE,
    _LOGO_MARK_ART,
    _view_display_name,
    _view_tabs_border_title,
)
from .scoring import _band_bucket, _group_by_ap

class ConnectionPanel(Static):
    DEFAULT_CSS = """
    ConnectionPanel {
        height: auto;
        min-height: 3;
        border: heavy $accent;
        padding: 0 1;
    }
    """

    def on_mount(self) -> None:
        self.border_title = t("Connection")
        self._paint(None)

    def update_connection(self, conn: Connection | None, inv: NetworkInventory) -> None:
        self._paint(conn, inv)

    def _paint(self, conn: Connection | None, inv: NetworkInventory | None = None) -> None:
        if conn is None:
            self.update(Text(t("(not associated)"), style="dim italic"))
            return
        assert inv is not None
        # Inventory match wins; otherwise fall through to the
        # auto-derived cluster label so the header reads
        # consistent with the Nearby table next to it (which
        # already shows ?XX:YY:ZZ for unmapped BSSIDs). Only when
        # we have no BSSID at all does the panel show "(unknown)".
        ap_name = (
            inv.resolve(conn.bssid)
            or (cluster_label(conn.bssid) if conn.bssid else None)
            or t("(unknown)")
        )
        band = _band_bucket(conn)
        header = Text()
        header.append(ap_name, style="bold cyan")
        if band:
            header.append(f"  {band}", style="cyan")
        if conn.country_code:
            header.append(t("  · country {cc}", cc=conn.country_code), style="dim")

        signal_bar = _signal_bar(conn.rssi_dbm)

        # Group of rows. Empty-valued rows (e.g. no IP yet) are omitted
        # rather than printing 'n/a' lines that take vertical space and
        # tell the user nothing.
        # AP vendor / brand (manufacturer name resolved from BSSID's
        # IEEE OUI prefix). Curated subset; unknown OUI returns None
        # and the row is omitted so we never print "Vendor: (unknown)".
        ap_vendor = lookup_ap_vendor(conn.bssid)

        rows: list[tuple[str, str]] = [
            (t("SSID"), _fmt(conn.ssid)),
            (
                t("BSSID"),
                f"{_fmt(conn.bssid)}"
                + (f"  ·  {ap_vendor}" if ap_vendor else ""),
            ),
            (
                t("Channel"),
                f"{_fmt(conn.channel)}  {_fmt(conn.channel_width_mhz, ' MHz')}  "
                f"{_fmt(conn.channel_band)}",
            ),
            (t("PHY / Sec"), f"{_fmt(conn.phy_mode)}   {_fmt(conn.security)}"),
            (
                t("Tx / Max"),
                # No trailing 'max' suffix on the second value - the
                # row label is already 'Tx / Max', so '286.0 Mbps /
                # 379 Mbps max' duplicates the word the user just
                # read on the left. Slash convention makes the order
                # unambiguous.
                #
                # `(idle)` annotation surfaces when the backend's
                # idle-cache substituted in the last non-zero rate
                # because `transmitRate()` momentarily reported 0
                # on the same AP. Without it the field flickered to
                # `n/a` on an otherwise-stable association.
                #
                # Drop the Max half entirely when CoreWLAN reports
                # Max < Tx (the radio cannot transmit faster than
                # its negotiated maximum; the inversion is a known
                # `maximumLinkSpeed()` staleness on macOS 26). The
                # standalone Tx Mbps reads correctly; rendering
                # both would say something self-contradictory.
                _tx_max_row_value(conn),
            ),
            (
                t("MCS / NSS"),
                t("{mcs}  ·  {nss}",
                  mcs=_fmt(conn.mcs_index),
                  nss=_fmt(conn.nss, t(" streams"))),
            ),
            (t("Noise"), _fmt(conn.noise_dbm, " dBm")),
        ]
        if conn.ip_address or conn.router_ip:
            rows.append((
                t("IP / Router"),
                f"{_fmt(conn.ip_address)}  →  {_fmt(conn.router_ip)}",
            ))
        if conn.interface_mac:
            rows.append((t("This Mac"), conn.interface_mac))

        body = Text()
        for label, value in rows:
            body.append("  " + pad_cells(label, 13), style="dim")
            body.append(f"{value}\n")
        signal_line = Text()
        signal_line.append("  " + pad_cells(t("Signal"), 13), style="dim")
        signal_line.append(_rssi_text(conn.rssi_dbm))
        signal_line.append("  ")
        signal_line.append(signal_bar)

        # Footnote: Apple's transmitRate (current data rate, can include
        # frame aggregation) and maximumLinkSpeed (radio capability max
        # at the negotiated PHY/MCS) come from different APIs and do not
        # always satisfy "current ≤ max". Only show the footnote when
        # both values are actually rendered (`_tx_max_row_value` hides
        # Max whenever Tx > Max).
        if (
            conn.tx_rate_mbps is not None
            and conn.max_link_speed_mbps is not None
            and conn.tx_rate_mbps <= conn.max_link_speed_mbps
        ):
            footnote = Text()
            footnote.append(
                t("  * Tx and Max use different CoreWLAN APIs and may diverge."),
                style="dim italic",
            )
            self.update(Group(header, Text(""), body, signal_line, Text(""), footnote))
        else:
            self.update(Group(header, Text(""), body, signal_line))


class ScanPanel(BaseListPanel):
    _VIEW_KEY = "wifi"
    _BODY_ID = "scan-body"
    _WAIT_BODY_ID = "#scan-body"
    _WAIT_CAPTION_KEY = "(scanning...)"
    _SUBTITLE_KEY = "Nearby BSSIDs"
    _SELECT_CALLBACK = "_wifi_set_selected"

    def update_scan(
        self,
        results: list[ScanResult],
        current: Connection | None,
        current_bssid: str | None,
        scanned_at: float | None,
        inv: NetworkInventory,
        sort_mode: str = "signal",
        *,
        selected_key: str | None = None,
    ) -> None:
        ago = "" if scanned_at is None else t(
            "  · scanned {n}s ago", n=int(time.monotonic() - scanned_at)
        )
        all_redacted = bool(results) and all(
            r.bssid is None and r.ssid is None for r in results
        )
        identity = t("  · identity TCC-redacted") if all_redacted else ""
        sort_label = t("  · sort: {mode}", mode=t(sort_mode))
        self.border_title = _view_tabs_border_title("wifi")
        self.border_subtitle = (
            t("Nearby BSSIDs") + f" ({len(results)}){ago}{identity}{sort_label}"
        )
        if not results:
            self._show_listening_wait(
                t("(no APs from last scan — likely throttle, retrying)")
            )
            self._set_y_map([])
            return
        self._clear_listening_wait()

        lines: list[Text] = [_header_line()]
        y_map: list[str | None] = [None]

        def _append_row(r: ScanResult, key: str) -> None:
            row = _scan_line(r, current_bssid, inv)
            if selected_key is not None and key == selected_key:
                row.stylize("reverse")
            lines.append(row)
            y_map.append(key)

        if sort_mode == "ap":
            groups = _group_by_ap(results, current_bssid, inv)
            flat_rows = [r for g in groups for r in g.rows]
            keys_iter = iter(_scan_row_keys(flat_rows))
            for group in groups:
                lines.append(_group_header(group, inv))
                y_map.append(None)
                for r in group.rows:
                    _append_row(r, next(keys_iter))
        else:
            cur = (current_bssid or "").lower()
            current_rows = [r for r in results if r.bssid and r.bssid.lower() == cur]
            other_rows = [r for r in results if not (r.bssid and r.bssid.lower() == cur)]
            other_rows.sort(
                key=lambda r: r.rssi_dbm if r.rssi_dbm is not None else -200,
                reverse=True,
            )
            ordered = current_rows + other_rows
            for r, key in zip(ordered, _scan_row_keys(ordered)):
                _append_row(r, key)
        self.query_one("#scan-body", Static).update(Group(*lines))
        self._set_y_map(y_map)
        self.scroll_selection_into_view(selected_key)


class EnvironmentPanel(Static):
    DEFAULT_CSS = """
    EnvironmentPanel {
        height: auto;
        min-height: 7;
        border: heavy $accent;
        padding: 0 1;
    }
    """

    def on_mount(self) -> None:
        self.border_title = t("Diagnostics")
        self.update(Text(t("(waiting for scan data...)"), style="dim italic"))

    def update_environment(
        self,
        results: list[ScanResult],
        current: Connection | None,
        *,
        link=None,
        env=None,
    ) -> None:
        """Render Wi-Fi-side diagnostics. Used while the user is on the
        Wi-Fi (default) view.

        ``link`` and ``env`` are the optional v0.7.0 tuples described
        in :func:`_environment_lines`; passing them in extends the
        existing five rows with the Link / Environment lines.
        """
        self.border_title = t("Diagnostics")
        if not results:
            self.update(Text(t("(waiting for scan data...)"), style="dim italic"))
            return
        self.update(Group(*_environment_lines(results, current, link=link, env=env)))

    def update_environment_ble(
        self,
        devices: list[BLEDevice],
        permission_state: str,
        connected: list[BLEDevice] | None = None,
    ) -> None:
        """Render BLE-side diagnostics. Used while the user is on the
        BLE view, so the panel describes the pool of personal / IoT
        devices around them rather than continuing to show Wi-Fi RF
        info that is irrelevant in this context.

        ``connected`` (schema-3) is optional for back-compat with
        callers that have not yet plumbed the connected list through;
        when supplied and non-empty, the diagnostics gain a fifth row
        summarising currently-connected peripherals.
        """
        self.border_title = t("Diagnostics")
        if permission_state != "granted":
            if permission_state == "denied":
                msg = t("(BLE diagnostics will appear after permission is granted)")
            elif permission_state in ("error", "unavailable", "incompatible"):
                msg = t("(BLE diagnostics unavailable)")
            else:
                msg = t("(BLE warming up — waiting for helper...)")
            self.update(Text(msg, style="dim italic"))
            return
        if not devices and not connected:
            self.update(Text(
                t("(no BLE devices yet — scanning...)"),
                style="dim italic",
            ))
            return
        self.update(Group(*_ble_diagnostic_lines(devices, connected)))

    def update_environment_mdns(self, devices: list) -> None:
        """Render mDNS / Bonjour-side diagnostics. Used while the user
        is on the mDNS view.
        """
        self.border_title = t("Diagnostics")
        if not devices:
            self.update(Text(
                t("(no Bonjour devices yet — scanning...)"),
                style="dim italic",
            ))
            return
        self.update(Group(*_bonjour_diagnostic_lines(devices)))

    def update_environment_lan(self, update) -> None:
        """Render LAN-inventory-side diagnostics. Used while the user
        is on the LAN view.

        ``update`` is a ``LANInventoryUpdate`` or ``None``. When None,
        the first sweep hasn't landed yet; show the same "sweeping…"
        placeholder the LAN panel renders below us so the two halves
        of the screen stay coherent.
        """
        self.border_title = t("Diagnostics")
        if update is None:
            self.update(Text(
                t("(sweeping subnet…)"),
                style="dim italic",
            ))
            return
        self.update(Group(*_lan_diagnostic_lines(update)))


class BLEPanel(BaseListPanel):
    """Nearby BLE devices, swapped into the third panel slot when the
    user toggles to the BLE view via the `n` binding."""

    _VIEW_KEY = "ble"
    _BODY_ID = "ble-body"
    _WAIT_BODY_ID = "#ble-body"
    _WAIT_CAPTION_KEY = "(no BLE devices yet — scanning...)"
    _SUBTITLE_KEY = "Nearby BLE devices"
    _SELECT_CALLBACK = "_ble_set_selected"

    @property
    def _y_to_id(self) -> list[str | None]:
        return getattr(self, "_y_to_key", [])

    @_y_to_id.setter
    def _y_to_id(self, value: list[str | None]) -> None:
        self._y_to_key = value

    def update_devices(
        self,
        devices: list[BLEDevice],
        connected: list[BLEDevice],
        permission_state: str,
        *,
        selected_id: str | None = None,
        sort_mode: str = "rssi",
    ) -> None:
        base_title = t("Nearby BLE devices")
        body = self.query_one("#ble-body", Static)

        self.border_title = _view_tabs_border_title("ble")
        if permission_state == "granted":
            total = len(devices) + len(connected)
            subtitle = base_title + f" ({total})"
            if sort_mode and sort_mode != "rssi":
                subtitle += t("  · sort: {mode}", mode=t(sort_mode))
            self.border_subtitle = subtitle
            if not devices and not connected:
                self._show_listening_wait(
                    t("(no BLE devices yet — scanning...)"))
                self._set_y_map([])
                return
            self._clear_listening_wait()
            lines: list[Text] = []
            y_map: list[str | None] = []
            if connected:
                lines.append(_ble_section_header("Connected", len(connected)))
                y_map.append(None)
                lines.append(_ble_header_line())
                y_map.append(None)
                for d in connected:
                    row = _ble_connected_row_line(d)
                    if selected_id is not None and d.identifier == selected_id:
                        row.stylize("reverse")
                    lines.append(row)
                    y_map.append(d.identifier)
                lines.append(Text(""))
                y_map.append(None)
            if devices:
                lines.append(_ble_section_header("Advertising", len(devices)))
                y_map.append(None)
                lines.append(_ble_header_line())
                y_map.append(None)
                now = datetime.now(devices[0].last_seen.tzinfo)
                for d in devices:
                    row = _ble_row_line(d, now)
                    if selected_id is not None and d.identifier == selected_id:
                        row.stylize("reverse")
                    lines.append(row)
                    y_map.append(d.identifier)
            body.update(Group(*lines))
            self._set_y_map(y_map)
            self.scroll_selection_into_view(selected_id)
            return

        self.border_subtitle = base_title
        self._set_y_map([])
        self._clear_listening_wait()
        if permission_state == "denied":
            body.update(Text(t("(BLE permission required)"),
                             style="dim italic"))
        elif permission_state == "unavailable":
            body.update(Text(
                t("(BLE helper unavailable — run `make helper` then re-open it)"),
                style="dim italic",
            ))
        elif permission_state == "incompatible":
            body.update(Text(
                t("(installed helper is too old; rebuild with `make helper`)"),
                style="dim italic",
            ))
        elif permission_state == "error":
            body.update(Text(
                t("(BLE error — Bluetooth may be off in Control Center)"),
                style="dim italic",
            ))
        else:
            body.update(Text(t("(BLE state unknown — waiting for helper)"),
                             style="dim italic"))


class BonjourPanel(BaseListPanel):
    """Nearby mDNS / Bonjour devices, swapped into the third panel slot."""

    _VIEW_KEY = "mdns"
    _BODY_ID = "mdns-body"
    _WAIT_BODY_ID = "#mdns-body"
    _WAIT_CAPTION_KEY = "(no Bonjour devices yet — scanning...)"
    _SUBTITLE_KEY = "Nearby Bonjour devices"
    _SELECT_CALLBACK = "_bonjour_set_selected"

    def update_devices(
        self, devices: list, *,
        selected_key: str | None = None,
        sort_mode: str = "service",
        lan_lookup=None,
    ) -> None:
        body = self.query_one("#mdns-body", Static)
        base_title = t("Nearby Bonjour devices")
        self.border_title = _view_tabs_border_title("mdns")
        if not devices:
            self.border_subtitle = base_title
            self._show_listening_wait(
                t("(no Bonjour devices yet — scanning...)"))
            self._set_y_map([])
            return
        self._clear_listening_wait()
        now = datetime.now(timezone.utc)
        if sort_mode == "by-host":
            row_specs = _bonjour_by_host_rows(devices, now, lan_lookup=lan_lookup)
        else:
            host_vendors: dict[str, str] = {}
            for d in devices:
                if d.vendor and d.host:
                    h = _normalize_bonjour_host(d.host)
                    if h and h not in host_vendors:
                        host_vendors[h] = d.vendor
            row_specs = [
                (
                    _bonjour_row_line(
                        d,
                        now,
                        lan_lookup=lan_lookup,
                        host_vendors=host_vendors,
                    ),
                    _bonjour_row_key(d),
                )
                for d in devices
            ]
        self.border_subtitle = (
            base_title + f" ({len(row_specs)})"
            + t("  · sort: {mode}", mode=t(sort_mode))
        )
        lines: list[Text] = [_bonjour_header_line()]
        y_map: list[str | None] = [None]
        for row, key in row_specs:
            if selected_key is not None and key == selected_key:
                row.stylize("reverse")
            lines.append(row)
            y_map.append(key)
        body.update(Group(*lines))
        self._set_y_map(y_map)
        self.scroll_selection_into_view(selected_key)


class LANPanel(BaseListPanel):
    """Nearby LAN hosts (ARP + ICMP discovery), swapped into the third panel slot."""

    _VIEW_KEY = "lan"
    _BODY_ID = "lan-body"
    _WAIT_BODY_ID = "#lan-body"
    _WAIT_CAPTION_KEY = "(sweeping subnet…)"
    _SUBTITLE_KEY = "Nearby LAN hosts"
    _SELECT_CALLBACK = "_lan_set_selected"

    def update_hosts(
        self,
        update,
        *,
        selected_mac: str | None = None,
        chip_anchor: datetime | None = None,
    ) -> None:
        body = self.query_one("#lan-body", Static)
        base_title = t("Nearby LAN hosts")
        self.border_title = _view_tabs_border_title("lan")
        if update is None or not update.hosts:
            self.border_subtitle = base_title
            self._show_listening_wait(t("(sweeping subnet…)"))
            self._set_y_map([])
            return
        self._clear_listening_wait()
        now = datetime.now(timezone.utc)
        self.border_subtitle = (
            base_title + f" ({len(update.hosts)})"
        )
        lines: list[Text] = [_lan_header_line()]
        y_map: list[str | None] = [None]
        for host in update.hosts:
            row = _lan_row_line(host, now, chip_anchor=chip_anchor)
            if selected_mac is not None and host.mac == selected_mac:
                row.stylize("reverse")
            lines.append(row)
            y_map.append(host.mac)
        body.update(Group(*lines))
        self._set_y_map(y_map)
        self.scroll_selection_into_view(selected_mac)


class EventsPanel(RichLog):
    """Unified Events panel.

    Replaces the v0.6.0 ``Roam log`` widget at the same slot and
    same height. Accepts roam, rf_stir, latency_spike, loss_burst,
    and link_state events through one ``append_event`` entry
    point; events are typed by a leading ``[ROAM]`` / ``[STIR]`` /
    ``[LATENCY]`` / ``[LOSS]`` / ``[LINK]`` prefix.
    """

    DEFAULT_CSS = """
    EventsPanel {
        height: 8;
        border: heavy $accent;
        padding: 0 1;
    }
    """

    def __init__(self, *args, **kwargs) -> None:
        # Cap the live bottom strip to 200 rows (EventRing / EventsScreen still
        # retains 1000) so back-dated out-of-order BLE repaints stay snappy in
        # 24x7 sessions.
        max_lines = kwargs.setdefault("max_lines", 200)
        super().__init__(*args, **kwargs)
        self._entries: deque[tuple[float, int, Text]] = deque(maxlen=max_lines)
        self._seq: int = 0

    def on_mount(self) -> None:
        self.border_title = t("Events")
        self._has_real_event = False
        self._entries.clear()
        self.write(Text(t("(no events yet)"), style="dim italic"))

    @staticmethod
    def _event_epoch(event: object) -> float:
        ts = getattr(event, "timestamp", None)
        if isinstance(ts, datetime):
            try:
                return ts.timestamp()
            except Exception:
                return time.time()
        return time.time()

    def append_event(self, event: object, inv: NetworkInventory) -> None:
        line = _event_format_line(event, inv)
        if line is None:
            return
        if not self._has_real_event:
            # First real event: drop the "(no events yet)" placeholder
            # so it doesn't sit above the live log forever.
            self.clear()
            self._has_real_event = True
        epoch = self._event_epoch(event)
        self._seq += 1
        entry = (epoch, self._seq, line)
        if not self._entries or epoch >= self._entries[-1][0]:
            self._entries.append(entry)
            self.write(line)
            return
        # Backdated arrival (e.g. presence-gated BLEDeviceSeenEvent stamped
        # with first_seen): insert in chronological order and repaint so the
        # bottom strip never displays timestamps moving backwards.
        ordered = list(self._entries)
        bisect.insort(ordered, entry, key=lambda item: (item[0], item[1]))
        maxlen = self._entries.maxlen
        if maxlen is not None and len(ordered) > maxlen:
            ordered = ordered[-maxlen:]
        self._entries = deque(ordered, maxlen=maxlen)
        prior_y = getattr(self, "scroll_y", 0)
        was_at_bottom = getattr(self, "is_vertical_scroll_end", True)
        self.clear()
        for _ep, _seq, row in self._entries:
            self.write(row, scroll_end=was_at_bottom)
        if not was_at_bottom:
            try:
                self.scroll_to(y=prior_y, animate=False)
            except Exception:
                pass

    # Back-compat shim so callers that still hand us roam events
    # straight from the WiFi poller (the docs/_capture_preview.py
    # synthetic seed in particular) keep working.
    def append_roam(self, event: RoamEvent, inv: NetworkInventory) -> None:
        self.append_event(event, inv)


class GroupedFooter(Static):
    """Custom footer that splits the main app's eight bindings into three
    semantic groups separated by ``│`` dividers. Replaces Textual's
    default flat ``Footer`` at the App level so the user can find the
    right key faster — "is this an app control, a scan action, or an
    info modal?" — without scanning a long undifferentiated row.

    Group layout, left to right:

    1. **App control**: ``q`` quit · ``p`` pause
    2. **Scan / view**: ``r`` rescan · ``s`` sort · ``n`` view-toggle ·
       ``z`` zoom · ``c`` re-roam (Wi-Fi view only)
    3. **Info**: ``?`` help · ``b`` basics

    The ``n`` binding's description is **dynamic** — it shows the OTHER
    view as the literal target ("→ BLE" while in Wi-Fi view, "→ Wi-Fi"
    while in BLE view). This is more discoverable than a static word
    like "View" / "视图" which gives the user no idea what pressing it
    will switch to.

    Modal screens (Help, Basics) keep their own inline close hint and
    are not affected by this widget.
    """

    DEFAULT_CSS = """
    GroupedFooter {
        dock: bottom;
        height: 1;
        background: $primary;
        color: $text;
        padding: 0 1;
    }
    """

    def on_mount(self) -> None:
        self.refresh_layout()

    def on_resize(self) -> None:
        self.refresh_layout()

    def refresh_layout(self) -> None:
        view_mode = getattr(self.app, "_view_mode", "wifi")
        # The label shows the literal name of the NEXT view in the
        # cycle (wifi → ble → mdns → lan → wifi). Sourced from the shared
        # _VIEW_DISPLAY_NAMES map so adding a view only touches one place.
        try:
            i = VIEW_CYCLE.index(view_mode)
        except ValueError:
            i = 0
        next_view = _view_display_name(VIEW_CYCLE[(i + 1) % len(VIEW_CYCLE)])

        scan_group: list[tuple[str, str]] = [
            ("r", t("Rescan")),
        ]
        # Sort (`s`) only applies to views with a sort cycle (`wifi`, `ble`,
        # and `mdns`); omit on `lan` so the footer never advertises a key
        # that silently mutates another view.
        if view_mode in ("wifi", "ble", "mdns"):
            scan_group.append(("s", t("Sort")))
        scan_group.extend([
            ("n", t("→ {view}", view=next_view)),
            ("z", t("Zoom")),
        ])
        # Re-roam bounces the Wi-Fi link — a Wi-Fi-view action only.
        if view_mode == "wifi":
            scan_group.append(("c", t("Re-roam")))
        groups: list[list[tuple[str, str]]] = [
            [("q", t("Quit")), ("p", t("Pause"))],
            scan_group,
            [
                ("m", t("Events")),
                ("k", t("Companion")),
                ("?", t("Help")),
                ("b", t("Basics")),
            ],
        ]

        # Adapt spacing on narrow terminals:
        #   - full (>= 134 cols): padded key badges + full labels
        #   - compact (100..133 cols): tight badges + full labels
        #   - ultra (< 100 cols, e.g. 80x24): concise labels so right-hand
        #     `m Events`, `k`, `? Help`, `b` never clip off the viewport.
        width = getattr(self.size, "width", 0) or getattr(
            getattr(self.app, "size", None), "width", 160
        )
        ultra = 0 < width < 100
        compact = 0 < width < 134
        out = Text(no_wrap=True, overflow="crop")
        if ultra:
            ultra_scan: list[tuple[str, str]] = [("r", "")]
            if view_mode in ("wifi", "ble", "mdns"):
                ultra_scan.append(("s", ""))
            ultra_scan.append(("n", f"→{next_view}"))
            ultra_scan.append(("z", ""))
            if view_mode == "wifi":
                ultra_scan.append(("c", ""))
            ultra_groups: list[list[tuple[str, str]]] = [
                [("q", t("Quit")), ("p", t("Pause"))],
                ultra_scan,
                [("m", t("Events")), ("k", ""), ("?", t("Help")), ("b", "")],
            ]
            for group_idx, group in enumerate(ultra_groups):
                if group_idx > 0:
                    out.append(" │ ", style="dim")
                for binding_idx, (key, desc) in enumerate(group):
                    if binding_idx > 0:
                        out.append(" ")
                    out.append(key, style="reverse bold")
                    if desc:
                        out.append(f" {desc}" if not desc.startswith("→") else desc)
            self.update(out)
            return

        sep = " │ " if compact else "  │  "
        gap = " " if compact else "  "
        for group_idx, group in enumerate(groups):
            if group_idx > 0:
                out.append(sep, style="dim")
            for binding_idx, (key, desc) in enumerate(group):
                if binding_idx > 0:
                    out.append(gap)
                if compact:
                    out.append(f"{key}", style="reverse bold")
                    out.append(f" {desc}")
                else:
                    out.append(f" {key} ", style="reverse bold")
                    out.append(f" {desc}")
        self.update(out)


class _LogoMark(Static):
    """The diting radar mark, in brand orange, rendered with half-blocks."""

    DEFAULT_CSS = """
    _LogoMark {
        width: 11;
        height: 3;
        padding: 0 1;
        color: #fea62b;
        text-style: bold;
        background: #121212;
    }
    """

    def __init__(self) -> None:
        super().__init__(_LOGO_MARK_ART)


class _TitleStack(Static):
    """Right column of the brand header: clock, title, subtitle.

    The widget pulls live state from ``self.app.title`` and
    ``self.app.sub_title`` so existing `self.sub_title = ...`
    assignments in the App continue to drive the live state — no
    explicit notification from the call site is required.
    """

    DEFAULT_CSS = """
    _TitleStack {
        width: 1fr;
        height: 3;
        padding: 0 1;
        background: #121212;
    }
    """

    def on_mount(self) -> None:
        self._render_lines()
        # 1 Hz tick keeps the clock current. Title and subtitle are
        # driven by reactive watchers so they update on the same
        # event loop tick as the underlying assignment.
        self.set_interval(1.0, self._render_lines)
        self.watch(self.app, "title", lambda *_: self._render_lines())
        self.watch(self.app, "sub_title", lambda *_: self._render_lines())

    def _render_lines(self) -> None:
        clock = datetime.now().strftime("%H:%M:%S")
        title = getattr(self.app, "title", "") or ""
        subtitle = getattr(self.app, "sub_title", "") or ""
        self.update(Group(
            Align.right(Text(clock, style="dim #e0e0e0")),
            Text(title, style="bold #e0e0e0"),
            Text(subtitle, style="dim #e0e0e0"),
        ))


class BrandHeader(Horizontal):
    """Replacement for Textual's default Header.

    Four rows tall: three rows of content (logo + title-stack) plus a
    one-cell-tall orange ``tall`` bottom border that doubles as the
    brand underbar. Layout contract pinned in
    ``openspec/specs/tui-shell/spec.md``.
    """

    DEFAULT_CSS = """
    BrandHeader {
        height: 4;
        background: #121212;
        border-bottom: tall #fea62b;
    }
    """

    def compose(self) -> ComposeResult:
        yield _LogoMark()
        yield _TitleStack()

