"""Per-entity detail and confirmation modal screens (Wi-Fi, BLE, Bonjour, LAN)."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from rich.console import Group
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .._ble_uuid import normalize_ble_uuid16 as _normalize_uuid
from ..ble import (
    BLEDevice,
    is_silent_device,
    service_category,
)
from ..environment import EnvironmentMonitor
from ..events import EventRing
from ..i18n import pad_cells, t
from ..models import Connection, ScanResult
from ..network import NetworkInventory, lookup_ap_vendor
from ..poller import RoamEvent
from .event_formatters import _ev_ts
from .formatters import (
    _format_duration_short,
    _format_reachable,
    _free_space_distance_m,
    _hex_dump,
    _is_enterprise,
    _kv_line,
    _looks_like_rotating_id,
    _rssi_sparkline,
    _strip_service_suffix,
)
from .scoring import (
    _band_bucket,
    _best_same_ssid_candidate,
)
from .styles import dialog_modal_css, scrollable_modal_css

class BLEDetailScreen(ModalScreen):
    """Detail view for a single BLE device.

    A1-phase framework: surfaces every BLEDevice field passively,
    including the schema-4 raw passthroughs (manufacturer_hex,
    service_data, tx_power, solicited / overflow service UUIDs).
    Decoders that turn those raw bytes into readable per-protocol
    structure (AirPods battery, Eddystone URL, RuuviTag temperature,
    etc.) plug in later — this screen renders whatever's available.
    """

    BINDINGS = [
        Binding("escape,i,q", "app.pop_screen", t("Close")),
    ]

    DEFAULT_CSS = scrollable_modal_css("BLEDetailScreen", "ble-detail", width=100)

    def __init__(
        self,
        *,
        device: BLEDevice,
        history: list[tuple[datetime, int]] | None = None,
    ) -> None:
        super().__init__()
        self._device = device
        # History snapshot at the moment the modal opened — we don't
        # live-update the sparkline since the user is reading detail,
        # not watching real-time. They can close + reopen to refresh.
        self._history = list(history or [])

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="ble-detail-content")
        footer = Static(
            Text(t("↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close"), style="dim"),
            id="ble-detail-footer",
        )
        yield Vertical(
            VerticalScroll(body, id="ble-detail-scroll"),
            footer,
            id="ble-detail-box",
        )

    def on_mount(self) -> None:
        self._update_title()

    def _update_title(self) -> None:
        d = self._device
        head = d.name or d.vendor or (
            t("(anonymous)") if is_silent_device(d) else t("(unknown)")
        )
        self.query_one("#ble-detail-box").border_title = (
            t("BLE device")
            + "  ·  " + head
        )

    # ------------------------------------------------------------------
    # Live navigation
    #
    # Same UX as Wi-Fi and Bonjour detail modals — the App's
    # ``action_select_prev`` / ``action_select_next`` calls
    # ``sync_to_app_selection`` here after advancing the cursor.
    # History is re-fetched per device so the sparkline updates as
    # the user walks the list.
    # ------------------------------------------------------------------

    def sync_to_app_selection(self) -> None:
        ident = getattr(self.app, "_ble_selected_id", None)
        if ident is None:
            return
        new_device = self.app._ble_lookup(ident)
        if new_device is None:
            return
        changed = new_device.identifier != self._device.identifier
        self._device = new_device
        self._history = list(self.app._ble_history.get(ident) or [])
        try:
            body = self.query_one("#ble-detail-content", Static)
        except Exception:
            return
        body.update(self._render_body())
        self._update_title()
        if changed:
            try:
                self.query_one("#ble-detail-scroll", VerticalScroll).scroll_to(y=0, animate=False)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render_body(self) -> Text:
        d = self._device
        from ..decoders import decode_all
        decoded = decode_all(d)
        out = Text()
        self._section_identity(out)
        out.append("\n")
        self._section_signal(out, decoded=decoded)
        out.append("\n")
        self._section_activity(out)
        out.append("\n")
        self._section_services(out)
        if d.solicited_service_uuids or d.overflow_service_uuids:
            out.append("\n")
            self._section_extra_uuids(out)
        # Decoded payload comes BEFORE the raw bytes — readers can see
        # "this is an iBeacon with UUID …" before scrolling past the
        # hex dumps. The section is omitted if no decoder matched.
        if decoded:
            out.append("\n")
            self._section_decoded(out, decoded)
        if d.vendor_id is not None or d.manufacturer_hex or (
            (d.type or d.device_class) and not d.service_data and not d.services
        ):
            out.append("\n")
            self._section_manufacturer_data(out)
        if d.service_data:
            out.append("\n")
            self._section_service_data(out)
        return out

    def _label(self, out: Text, name: str, value: str | None,
               *, label_w: int = 14, dim_when_empty: bool = True) -> None:
        out.append("  " + pad_cells(name, label_w) + "  ", style="dim")
        if value is None or value == "":
            out.append(t("—") + "\n", style="dim italic")
        elif dim_when_empty and value in {t("(unknown)"), t("(anonymous)"), "—"}:
            out.append(value + "\n", style="dim")
        else:
            out.append(value + "\n", style="white")

    def _heading(self, out: Text, label: str) -> None:
        out.append(label + "\n", style="bold cyan")

    def _section_identity(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Identity"))
        if d.name and _looks_like_rotating_id(d.name):
            # List view substituted `(rotating ID)` for the name
            # column; surface the helper's raw string here so the
            # user can still see exactly what was advertised.
            self._label(out, t("name"), t("(rotating ID)"))
            self._label(out, t("Raw name"), d.name)
        else:
            self._label(out, t("name"), d.name)
        vendor_str = d.vendor
        if vendor_str and d.vendor_id is not None:
            vendor_str = f"{d.vendor}  (cid {d.vendor_id} / 0x{d.vendor_id:04x})"
        elif d.vendor_id is not None and not d.vendor:
            vendor_str = f"cid {d.vendor_id} / 0x{d.vendor_id:04x}  ({t('vendor unknown')})"
        self._label(out, t("vendor"), vendor_str)
        self._label(out, t("type"), t(d.type) if d.type else None)
        self._label(out, t("device class"), t(d.device_class) if d.device_class else None)
        self._label(out, t("identifier"), d.identifier)
        flags: list[str] = []
        if d.is_connected:
            flags.append(t("connected"))
        if d.is_connectable:
            flags.append(t("connectable"))
        self._label(out, t("flags"), ", ".join(flags) if flags else None)

    def _section_signal(self, out: Text, *, decoded: dict | None = None) -> None:
        d = self._device
        self._heading(out, t("Signal"))
        if d.rssi_dbm is None:
            self._label(out, t("RSSI"), None)
        else:
            rssi_str = f"{d.rssi_dbm} dBm"
            if d.rssi_smooth is not None and d.rssi_smooth != d.rssi_dbm:
                rssi_str += f"  ({t('smoothed')} {d.rssi_smooth} dBm)"
            self._label(out, t("RSSI"), rssi_str)
        if d.tx_power_dbm is not None:
            self._label(out, t("tx power"), f"{d.tx_power_dbm} dBm")
        else:
            self._label(out, t("tx power"), None)
        # Distance reference at 1 m: prefer iBeacon calibrated RSSI@1m when
        # present; otherwise convert BLE AD Type 0x0A antenna Tx Power (>= -20
        # dBm at 0 m) by subtracting 41 dB 2.45 GHz 1 m free-space path loss.
        ref_1m: int | None = None
        if decoded and isinstance(decoded.get("ibeacon.tx_power"), int):
            ref_1m = decoded["ibeacon.tx_power"]
        elif decoded and isinstance(decoded.get("eddystone.tx_power_at_0m"), int):
            ref_1m = decoded["eddystone.tx_power_at_0m"] - 41
        elif d.tx_power_dbm is not None:
            ref_1m = d.tx_power_dbm - 41 if d.tx_power_dbm >= -20 else d.tx_power_dbm
        if ref_1m is not None and d.rssi_dbm is not None:
            dist = _free_space_distance_m(ref_1m, d.rssi_dbm)
            if dist is not None:
                self._label(out, t("distance"),
                            f"~{dist:.1f} m  ({t('rough free-space estimate')})")
        if self._history:
            spark = _rssi_sparkline(self._history)
            if spark:
                rssi_values = [s[1] for s in self._history]
                lo = min(rssi_values)
                hi = max(rssi_values)
                span_s = (
                    self._history[-1][0] - self._history[0][0]
                ).total_seconds()
                if lo == hi:
                    range_str = f"{lo} dBm"
                else:
                    range_str = f"{lo}..{hi} dBm"
                # Sub-second windows used to render as `over 0s`
                # (int() truncates 0.3 → 0), which read as broken
                # metadata when N samples all arrived within the
                # same poller tick. Render `<1s` when the rounding
                # would have produced 0.
                span_str = f"{int(span_s)}s" if span_s >= 1 else "<1s"
                summary = (
                    f"{spark}  {range_str}  ({len(self._history)} "
                    f"{t('samples over')} {span_str})"
                )
                self._label(out, t("rssi history"), summary)

    def _section_activity(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Activity"))
        now = datetime.now(d.last_seen.tzinfo)
        first_ago = (now - d.first_seen).total_seconds()
        last_ago = (now - d.last_seen).total_seconds()
        self._label(out, t("first seen"),
                    f"{_format_duration_short(first_ago)} {t('ago')}")
        self._label(out, t("last seen"),
                    f"{_format_duration_short(last_ago)} {t('ago')}")
        # Connected peripherals come from IOBluetoothDevice and never
        # go through the advertising callback, so ``ad_count`` stays
        # at 0. Hide the row rather than printing "0", which reads as
        # a bug.
        if not d.is_connected:
            ad_str = str(d.ad_count)
            # If we've seen at least 2 ads spanning >0 s, surface the
            # observed broadcast interval. iBeacons fire every ~100
            # ms, low-power sensors fire every 10-30 s — this number
            # is the user's quickest way to tell a chatty device from
            # a well-behaved one.
            span = (d.last_seen - d.first_seen).total_seconds()
            if d.ad_count >= 2 and span > 0:
                interval_ms = (span / max(1, d.ad_count - 1)) * 1000.0
                ad_str += "  (" + t(
                    "~{n} ms between ads", n=f"{interval_ms:.0f}",
                ) + ")"
            self._label(out, t("ad count"), ad_str)
        if d.merged_count > 1:
            self._label(out, t("merged"),
                        f"{d.merged_count}  ({t('rotated UUIDs folded')})")

    def _section_services(self, out: Text) -> None:
        d = self._device
        if not d.services:
            self._heading(out, t("Services"))
            # Placeholder is a single descriptive line, NOT a
            # label / value pair — `_label(name, None)` would append
            # a "no value" em-dash and produce "(none advertised)—".
            out.append(
                "  " + t("(none advertised)") + "\n",
                style="dim italic",
            )
            return
        self._heading(out, t("Services") + f"  ({len(d.services)})")
        for s in d.services:
            short = _normalize_uuid(s)
            raw_cat = service_category(s)
            cat = t(raw_cat) if raw_cat else "?"
            out.append(f"  {pad_cells(short, 10)}  {cat}\n", style="white")

    def _section_extra_uuids(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Extra UUID lists"))
        if d.solicited_service_uuids:
            self._label(
                out, t("solicited"),
                ", ".join(d.solicited_service_uuids),
            )
        if d.overflow_service_uuids:
            self._label(
                out, t("overflow"),
                ", ".join(d.overflow_service_uuids),
            )

    def _section_manufacturer_data(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Manufacturer data"))
        if d.vendor_id is None and d.manufacturer_hex is None:
            out.append(
                "  " + t("(no manufacturer-specific data)") + "\n",
                style="dim italic",
            )
            return
        if d.vendor_id is not None:
            cid_str = f"cid {d.vendor_id} / 0x{d.vendor_id:04x}"
            if d.vendor:
                cid_str += f"  ·  {d.vendor}"
            out.append("  " + cid_str + "\n", style="white")
        if d.type:
            out.append("  " + t("decoded as") + f": {t(d.type)}\n",
                       style="cyan")
        if d.device_class:
            out.append("  " + t("device class") + f": {t(d.device_class)}\n",
                       style="cyan")
        if d.manufacturer_hex:
            byte_count = len(d.manufacturer_hex) // 2
            out.append(
                f"  {t('raw payload')}  ·  {byte_count} {t('bytes')}\n",
                style="white",
            )
            dump = _hex_dump(d.manufacturer_hex)
            for line in dump.split("\n"):
                out.append(f"    {line}\n", style="dim")

    def _section_decoded(self, out: Text, decoded: dict) -> None:
        """Render decoded fields. Groups keys by their ``protocol.``
        prefix so e.g. ``ibeacon.uuid`` / ``ibeacon.major`` cluster
        under one ``iBeacon`` heading instead of being intermixed
        with ``eddystone.url`` etc.
        """
        self._heading(out, t("Decoded payload"))
        # Group by protocol prefix
        by_proto: dict[str, list[tuple[str, object]]] = {}
        for k, v in sorted(decoded.items()):
            if "." in k:
                proto, _, leaf = k.partition(".")
            else:
                proto, leaf = "misc", k
            by_proto.setdefault(proto, []).append((leaf, v))
        for proto, items in by_proto.items():
            out.append("  " + proto + "\n", style="bold")
            for leaf, value in items:
                out.append("    " + pad_cells(leaf, 18) + "  ", style="dim")
                out.append(str(value) + "\n", style="white")

    def _section_service_data(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Service data") + f"  ({len(d.service_data)})")
        for uuid, hex_blob in d.service_data:
            short = _normalize_uuid(uuid)
            raw_cat = service_category(uuid)
            cat = t(raw_cat) if raw_cat else t("(uncategorised)")
            byte_count = len(hex_blob) // 2
            out.append(
                f"  {short}  ·  {cat}  ·  {byte_count} {t('bytes')}\n",
                style="white",
            )
            dump = _hex_dump(hex_blob)
            for line in dump.split("\n"):
                out.append(f"    {line}\n", style="dim")


class JoinConfirmScreen(ModalScreen[bool]):
    """Yes/no confirmation gate for the `j` join action.

    Sits between the detail-modal `j` press and any backend work.
    Two reasons to make this explicit rather than just calling
    `Backend.associate` on the keypress:

    1. Cross-SSID joins are not hitless — the radio MUST disassociate
       from the current AP before associating with the new one, and
       the new SSID's DHCP lease almost always yields a different IP
       (resetting every open TCP connection on the old address).
       See the change's `design.md` §D7. The user pressed `j`, but
       they may not have thought through the SSH session / call /
       upload they have open. The body text spells this out.
    2. `j` is a single character — easy to reflex-press while
       reading the detail of a neighbouring AP. Default-focusing the
       Cancel button makes the destructive default the safer one.

    Dismisses with `True` (Join) or `False` (Cancel / Esc).
    """

    BINDINGS = [
        Binding("escape", "cancel", show=False),
        Binding("n", "cancel", show=False),
        Binding("q", "cancel", show=False),
        Binding("y", "confirm", show=False),
    ]

    DEFAULT_CSS = dialog_modal_css("JoinConfirmScreen", "join-confirm", width=70, body_margin_bottom=1)

    def __init__(self, *, ssid: str) -> None:
        super().__init__()
        self._ssid = ssid

    def compose(self) -> ComposeResult:
        prompt = Text()
        prompt.append(t("Switch to {ssid}?", ssid=self._ssid) + "\n\n",
                      style="bold white")
        # The gap warning renders on every confirm: spec
        # `wifi-detail-modal` requirement "the join confirmation
        # modal SHALL warn the user that the switch is not
        # hitless".
        prompt.append(
            t(
                "Current Wi-Fi will disconnect for ~2-5 s. "
                "Open TCP connections (SSH, calls, transfers) "
                "on the current IP will reset."
            ),
            style="dim",
        )
        body = Static(prompt, id="join-confirm-body")
        footer = Static(
            Text(
                f"  [y] {t('Join')}    [n / Esc] {t('Cancel')}  ",
                style="dim",
            ),
            id="join-confirm-footer",
        )
        yield Vertical(body, footer, id="join-confirm-box")

    def on_mount(self) -> None:
        # Border title mirrors the prompt for screen readers / users
        # walking the modal stack via Textual's command palette.
        self.query_one("#join-confirm-box").border_title = t(
            "Switch to {ssid}?", ssid=self._ssid
        )

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class WifiDetailScreen(ModalScreen):
    """Detail view for a single Wi-Fi scan row.

    Renders every ``ScanResult`` field grouped into Identity / Radio /
    Signal / Beacon IE / Activity sections. Sections whose fields are
    all absent are omitted entirely so a row with no schema-3 beacon
    IE data doesn't get an empty header.

    Live navigation: ``up`` / ``down`` move the underlying panel's
    selection AND re-render the modal body so the user can walk a
    list of APs without closing and reopening the modal each time.
    The arrow-key binding lives on the App (so the same physical
    keys still drive the list when no modal is open); the App calls
    back into ``sync_to_app_selection`` after advancing the cursor.
    """

    BINDINGS = [
        Binding("escape,i,q", "app.pop_screen", t("Close")),
        # `j` initiates a cross-SSID join of the inspected row. Routes
        # through `JoinConfirmScreen` first so a reflexive keypress
        # does not tear down the user's current connection silently.
        # Enterprise / 802.1X rows short-circuit to a notify rather
        # than open the confirm — CWInterface.associate can't carry
        # EAP credentials so prompting would be a lie.
        Binding("j", "wifi_join", t("Join")),
    ]

    DEFAULT_CSS = scrollable_modal_css("WifiDetailScreen", "wifi-detail", width=100)

    def __init__(
        self,
        *,
        scan: ScanResult,
        connection: Connection | None,
        inv: NetworkInventory,
        environment_monitor: "EnvironmentMonitor | None" = None,
        event_ring: "EventRing | None" = None,
        latest_scan: "list[ScanResult] | None" = None,
    ) -> None:
        super().__init__()
        self._scan = scan
        self._conn = connection
        self._inv = inv
        # New context refs — supplied by the App so the modal can
        # render Signal history (env monitor), Same physical AP
        # (latest scan + inv grouping), Roam history (event ring),
        # and Recommendation (latest scan + connection). Each defaults
        # to None so existing fixtures + tests that construct the
        # modal directly without these refs still work; sections
        # whose ref is None are omitted by the section method.
        self._env_monitor = environment_monitor
        self._event_ring = event_ring
        self._latest_scan = latest_scan or []
        self._last_synced_key: str | None = None

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="wifi-detail-content")
        footer = Static(
            Text(self._footer_text(), style="dim"),
            id="wifi-detail-footer",
        )
        yield Vertical(
            VerticalScroll(body, id="wifi-detail-scroll"),
            footer,
            id="wifi-detail-box",
        )

    def on_mount(self) -> None:
        self._update_title()

    def _footer_text(self) -> str:
        # Personal vs Enterprise determines whether `j` is offered.
        # Enterprise / 802.1X cannot flow through
        # CWInterface.associate(toNetwork:password:), so we surface
        # the hint inline rather than letting the user press `j`
        # only to be told no.
        if _is_enterprise(self._scan):
            return t(
                "↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close · "
                "j: Enterprise networks must be joined from the system Wi-Fi menu"
            )
        return t("↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close · j to join")

    def _update_title(self) -> None:
        head = self._scan.ssid or t("(hidden)")
        self.query_one("#wifi-detail-box").border_title = (
            t("Wi-Fi access point") + "  ·  " + head
        )

    # ------------------------------------------------------------------
    # Live navigation
    #
    # Called by ``DitingApp.action_select_prev/next`` after the App
    # advances the Wi-Fi selection. Re-renders the body to track the
    # new selection so the user can walk the list without closing +
    # reopening the modal.
    # ------------------------------------------------------------------

    def sync_to_app_selection(self) -> None:
        key = getattr(self.app, "_wifi_selected_key", None)
        if key is None:
            return
        new_scan = self.app._wifi_lookup(key)
        if new_scan is None:
            return
        prev_key = (
            self._last_synced_key
            if self._last_synced_key is not None
            else (
                (self._scan.bssid or "").lower().replace(":", "").replace("-", "")
                or f"{self._scan.ssid or ''}#{self._scan.channel if self._scan.channel is not None else '?'}"
            )
        )
        changed = key != prev_key
        self._last_synced_key = key
        self._scan = new_scan
        self._conn = self.app._latest_connection
        self._latest_scan = list(getattr(self.app, "_cached_scan", ()) or ())
        try:
            body = self.query_one("#wifi-detail-content", Static)
        except Exception:
            return
        body.update(self._render_body())
        self._update_title()
        if changed:
            try:
                self.query_one("#wifi-detail-scroll", VerticalScroll).scroll_to(y=0, animate=False)
            except Exception:
                pass
        # Footer text depends on the inspected row's security type
        # (Enterprise rows get the "use the system Wi-Fi menu" hint
        # instead of "j to join"), so refresh it alongside the body.
        try:
            footer = self.query_one("#wifi-detail-footer", Static)
            footer.update(Text(self._footer_text(), style="dim"))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Join action
    #
    # `j` on the detail modal initiates a cross-SSID join. Enterprise
    # rows short-circuit to a notify; everything else pushes a
    # `JoinConfirmScreen` and dispatches `Backend.associate` only
    # after the user confirms.
    # ------------------------------------------------------------------

    def action_wifi_join(self) -> None:
        scan = self._scan
        if not scan.ssid:
            # Hidden SSIDs cannot be the target of CWInterface.associate
            # (we have no SSID string to pass). Refuse gracefully.
            self.app.notify(t("Cannot join a hidden SSID"), severity="warning")
            return
        cur = self._conn
        if (
            cur is not None
            and cur.bssid
            and scan.bssid
            and cur.bssid.lower() == scan.bssid.lower()
        ):
            self.app.notify(t("Already connected to this access point"), severity="information")
            return
        if _is_enterprise(scan):
            self.app.notify(
                t(
                    "Cannot join {ssid}: Enterprise / 802.1X networks "
                    "must be joined from the system Wi-Fi menu first; "
                    "diting can use the saved credential afterwards.",
                    ssid=scan.ssid,
                ),
                severity="error",
            )
            return
        # Push a confirmation modal; the user must confirm before
        # any backend work runs. Result handler dispatches the
        # actual `Backend.associate` call on confirm.
        ssid = scan.ssid
        bssid = scan.bssid

        def _after_confirm(yes: bool | None) -> None:
            if yes is True:
                self.app._dispatch_wifi_join(ssid=ssid, bssid=bssid)

        self.app.push_screen(JoinConfirmScreen(ssid=ssid), _after_confirm)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render_body(self) -> Text:
        out = Text()
        self._section_identity(out)
        out.append("\n")
        self._section_radio(out)
        out.append("\n")
        self._section_signal(out)
        if self._signal_history_has_data():
            out.append("\n")
            self._section_signal_history(out)
        if self._beacon_ie_has_data():
            out.append("\n")
            self._section_beacon_ie(out)
        if self._siblings_has_data():
            out.append("\n")
            self._section_siblings(out)
        if self._roam_history_has_data():
            out.append("\n")
            self._section_roam_history(out)
        if self._recommendation_has_data():
            out.append("\n")
            self._section_recommendation(out)
        out.append("\n")
        self._section_activity(out)
        return out

    def _label(self, out: Text, name: str, value: str | None,
               *, label_w: int = 16) -> None:
        out.append("  " + pad_cells(name, label_w) + "  ", style="dim")
        if value is None or value == "":
            out.append(t("—") + "\n", style="dim italic")
        elif value in {t("(unknown)"), t("(hidden)"), "—"}:
            out.append(value + "\n", style="dim")
        else:
            out.append(value + "\n", style="white")

    def _heading(self, out: Text, label: str) -> None:
        out.append(label + "\n", style="bold cyan")

    def _section_identity(self, out: Text) -> None:
        r = self._scan
        head_label = t("Identity")
        is_associated = (
            self._conn is not None
            and self._conn.bssid is not None
            and r.bssid is not None
            and self._conn.bssid.lower() == r.bssid.lower()
        )
        if is_associated:
            head_label += "  ·  " + t("(associated)")
        # `(joining…)` annotation: the user has confirmed a join of
        # this SSID and we're waiting on either the next 1 Hz poll
        # to report the new association or the helper to report
        # failure. The state lives on the App so a modal re-render
        # from `sync_to_app_selection` picks up the latest snapshot;
        # the deadline (~10 s) keeps a hung helper from leaving the
        # annotation stuck forever.
        #
        # Wrapped in try/except because `Screen.app` raises
        # `textual._context.NoActiveAppError` (a `RuntimeError`) when
        # the screen isn't mounted on a running App — which is
        # exactly how the unit tests construct this modal (direct
        # instantiation + `_render_body()` without a Pilot). Outside
        # a running app there's nothing to render for `(joining…)`
        # anyway, so any access failure means "no annotation".
        joining = None
        try:
            joining = getattr(self.app, "_app_joining_to", None)
        except Exception:
            pass
        if joining is not None:
            target_ssid, deadline = joining
            if (
                r.ssid is not None
                and target_ssid == r.ssid
                and datetime.now().astimezone() < deadline
            ):
                head_label += "  ·  " + t("(joining…)")
        self._heading(out, head_label)
        # SSID
        if r.ssid:
            self._label(out, t("SSID"), r.ssid)
        else:
            self._label(out, t("SSID"), t("(hidden)"))
        # BSSID — when redacted by TCC, surface an actionable hint.
        if r.bssid:
            self._label(out, t("BSSID"), r.bssid)
            vendor = lookup_ap_vendor(r.bssid)
            if vendor:
                self._label(out, t("vendor"), vendor)
        else:
            self._label(
                out, t("BSSID"),
                t("(redacted by TCC — grant Location Services for full data)"),
            )
        # AP name from aps.yaml inventory only (no external lookup).
        ap_name = self._inv.resolve(r.bssid) if r.bssid else None
        if ap_name:
            self._label(out, t("AP name"), ap_name)

    def _section_radio(self, out: Text) -> None:
        r = self._scan
        self._heading(out, t("Radio"))
        self._label(out, t("channel"),
                    str(r.channel) if r.channel is not None else None)
        band = _band_bucket(r)
        self._label(out, t("band"), band)
        self._label(out, t("channel width"),
                    f"{r.channel_width_mhz} MHz"
                    if r.channel_width_mhz is not None else None)
        self._label(out, t("PHY mode"), r.phy_mode)
        self._label(out, t("security"), r.security)

    def _section_signal(self, out: Text) -> None:
        r = self._scan
        self._heading(out, t("Signal"))
        self._label(out, t("RSSI"),
                    f"{r.rssi_dbm} dBm" if r.rssi_dbm is not None else None)
        self._label(out, t("noise"),
                    f"{r.noise_dbm} dBm" if r.noise_dbm is not None else None)
        if r.rssi_dbm is not None and r.noise_dbm is not None:
            self._label(out, t("SNR"), f"{r.rssi_dbm - r.noise_dbm} dB")

    def _beacon_ie_has_data(self) -> bool:
        r = self._scan
        return (
            r.bss_load_pct is not None
            or r.bss_station_count is not None
            or r.supports_802_11r is not None
            or r.supports_802_11k is not None
            or r.supports_802_11v is not None
        )

    def _section_beacon_ie(self, out: Text) -> None:
        r = self._scan
        self._heading(out, t("Beacon IE"))
        if r.bss_load_pct is not None:
            self._label(out, t("BSS load"), f"{r.bss_load_pct}%")
        if r.bss_station_count is not None:
            self._label(out, t("BSS station count"), str(r.bss_station_count))
        # Render each 802.11r/k/v flag only when the helper surfaced
        # a Boolean for it. Older helpers omit the field entirely; we
        # do not show `—` for those, since the absence is "helper too
        # old", not "AP doesn't support it".
        for label_key, value in (
            ("802.11r", r.supports_802_11r),
            ("802.11k", r.supports_802_11k),
            ("802.11v", r.supports_802_11v),
        ):
            if value is not None:
                self._label(out, t(label_key), t("yes") if value else t("no"))

    # -------- Signal history (sparkline + σ band) --------

    def _signal_history_samples(self) -> list[tuple[datetime, int]]:
        """Pull this BSSID's RSSI history from the env monitor when
        both the monitor ref and the BSSID are available. Empty list
        means "omit the section."
        """
        if self._env_monitor is None or not self._scan.bssid:
            return []
        return self._env_monitor.get_rssi_history(self._scan.bssid)

    def _signal_history_has_data(self) -> bool:
        return len(self._signal_history_samples()) >= 2

    def _section_signal_history(self, out: Text) -> None:
        self._heading(out, t("Signal history"))
        samples = self._signal_history_samples()
        sparkline = _rssi_sparkline(samples)
        rssis = [r for _, r in samples]
        lo, hi = min(rssis), max(rssis)
        self._label(
            out, t("history"),
            f"{sparkline}  {lo}..{hi} dBm  ({t('{n} samples', n=len(samples))})",
        )
        # σ baseline + label: reuse the env monitor's per-AP baseline
        # so the modal agrees with the diagnostics panel.
        if self._env_monitor is not None and self._scan.bssid:
            baseline = self._env_monitor.get_baseline(self._scan.bssid)
            if baseline is not None and baseline.current_sigma is not None:
                # "stable" vs "active" uses the same threshold the
                # aggregate label uses elsewhere. The detail modal
                # doesn't try to distinguish "noisy" — that's an
                # aggregate-only concept today.
                label = (
                    t("active") if baseline.current_sigma >= 3.0
                    else t("stable")
                )
                self._label(
                    out, t("σ"),
                    f"{baseline.current_sigma} dB  ·  {label}",
                )

    # -------- Same physical AP (sibling BSSIDs) --------

    def _siblings(self) -> list[ScanResult]:
        """Other rows from latest_scan that share a physical AP with
        the inspected BSSID per inventory grouping. Empty when the
        AP is a singleton or BSSID is missing.
        """
        if not self._scan.bssid or not self._latest_scan:
            return []
        this = self._scan.bssid.lower()
        out: list[ScanResult] = []
        for r in self._latest_scan:
            if r.bssid is None:
                continue
            if r.bssid.lower() == this:
                continue
            if self._inv.is_same_ap(this, r.bssid):
                out.append(r)
        out.sort(key=lambda r: r.rssi_dbm or -200, reverse=True)
        return out

    def _siblings_has_data(self) -> bool:
        return bool(self._siblings())

    def _section_siblings(self, out: Text) -> None:
        self._heading(out, t("Same physical AP"))
        for r in self._siblings():
            band = _band_bucket(r) or "?"
            rssi = f"{r.rssi_dbm} dBm" if r.rssi_dbm is not None else "—"
            self._label(
                out,
                r.bssid or "?",
                f"ch {r.channel}  ·  {band}  ·  {rssi}",
            )

    # -------- Roam history involving this BSSID --------

    def _roam_history_events(self) -> list[RoamEvent]:
        if self._event_ring is None or not self._scan.bssid:
            return []
        this = self._scan.bssid.lower()
        out: list[RoamEvent] = []
        # snapshot() is newest-first; cap at 10.
        for ev in self._event_ring.snapshot():
            if not isinstance(ev, RoamEvent):
                continue
            if (ev.previous_bssid.lower() == this
                    or ev.new_bssid.lower() == this):
                out.append(ev)
                if len(out) >= 10:
                    break
        return out

    def _roam_history_has_data(self) -> bool:
        return bool(self._roam_history_events())

    def _section_roam_history(self, out: Text) -> None:
        self._heading(out, t("Roam history"))
        for ev in self._roam_history_events():
            ts = _ev_ts(ev)
            tag = (
                t("[same-AP]")
                if self._inv.is_same_ap(ev.previous_bssid, ev.new_bssid)
                else t("[cross-AP]")
            )
            self._label(
                out, ts,
                f"{tag}  {ev.previous_bssid}  →  {ev.new_bssid}",
            )

    # -------- Recommendation (clearly-better same-SSID candidate) --------

    def _recommendation(self) -> tuple[ScanResult, int] | None:
        """Mirror of the diagnostics panel's clearly-better rule, but
        only fires when the inspected row is the currently-associated
        BSSID — otherwise the recommendation doesn't apply (the user
        isn't on this row to begin with).
        """
        if self._conn is None or not self._latest_scan:
            return None
        if not self._scan.bssid or not self._conn.bssid:
            return None
        if self._scan.bssid.lower() != self._conn.bssid.lower():
            return None
        return _best_same_ssid_candidate(self._latest_scan, self._conn)

    def _recommendation_has_data(self) -> bool:
        return self._recommendation() is not None

    def _section_recommendation(self, out: Text) -> None:
        rec = self._recommendation()
        if rec is None:
            return
        candidate, delta_db = rec
        self._heading(out, t("Recommendation"))
        band = _band_bucket(candidate) or "?"
        self._label(
            out, t("better candidate"),
            t(
                "consider switching to {bssid} on {band}  ·  +{delta} dB",
                bssid=candidate.bssid or "?",
                band=band, delta=delta_db,
            ),
        )

    def _section_activity(self, out: Text) -> None:
        r = self._scan
        self._heading(out, t("Activity"))
        if r.country_code:
            self._label(out, t("country code"), r.country_code)
        now = datetime.now(r.timestamp.tzinfo)
        last_ago = (now - r.timestamp).total_seconds()
        self._label(out, t("last seen"),
                    f"{_format_duration_short(last_ago)} {t('ago')}")


class BonjourDetailScreen(ModalScreen):
    """Detail view for a single Bonjour service-instance.

    Renders every ``BonjourDevice`` field. The TXT-records section
    folds values longer than 60 characters to a ``<N-byte payload>``
    placeholder + a one-line hex preview so AirPlay receivers with
    30+ TXT keys don't blow out the modal height.

    Live navigation: ``up`` / ``down`` move the underlying panel's
    selection and re-render the modal body. The arrow-key binding
    lives on the App; the App calls back into ``sync_to_app_selection``
    after advancing the cursor.
    """

    BINDINGS = [
        Binding("escape,i,q", "app.pop_screen", t("Close")),
    ]

    DEFAULT_CSS = scrollable_modal_css("BonjourDetailScreen", "bonjour-detail", width=100)

    def __init__(
        self,
        *,
        device,
        latest_mdns: "list | None" = None,
        latest_ble: "list | None" = None,
        latest_connection: "Connection | None" = None,
        lan_host=None,
    ) -> None:
        super().__init__()
        self._device = device
        # Context refs — supplied by the App so the modal can render
        # "Other services on this host" (latest_mdns) and the
        # cross-surface correlation rules (latest_ble + connection).
        # All default to None so existing fixtures + tests that
        # construct the modal directly without these refs still work;
        # sections whose ref is None / empty are omitted by the
        # section method.
        self._latest_mdns = latest_mdns or []
        self._latest_ble = latest_ble or []
        self._latest_connection = latest_connection
        # LAN cross-reference — the LANHost serving the device's
        # first IPv4 address, when one is on the LAN inventory side.
        # Drives the new `LAN host` section that surfaces MAC / OUI
        # vendor / device class / TTL / NBNS / UPnP enrichments the
        # Bonjour announcement doesn't carry. None when the App
        # didn't supply it (test fixtures) or no LAN row matches.
        self._lan_host = lan_host

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="bonjour-detail-content")
        footer = Static(
            Text(t("↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close"), style="dim"),
            id="bonjour-detail-footer",
        )
        yield Vertical(
            VerticalScroll(body, id="bonjour-detail-scroll"),
            footer,
            id="bonjour-detail-box",
        )

    def on_mount(self) -> None:
        self._update_title()

    def _update_title(self) -> None:
        d = self._device
        head = _strip_service_suffix(d.name or "", d.service_type) or d.name
        self.query_one("#bonjour-detail-box").border_title = (
            t("Bonjour service") + "  ·  " + (head or t("(unknown)"))
        )

    # ------------------------------------------------------------------
    # Live navigation
    # ------------------------------------------------------------------

    def sync_to_app_selection(self) -> None:
        key = getattr(self.app, "_bonjour_selected_key", None)
        if key is None:
            return
        new_device = self.app._bonjour_lookup(key)
        if new_device is None:
            return
        changed = (
            (new_device.name, new_device.service_type)
            != (self._device.name, self._device.service_type)
        )
        self._device = new_device
        # Keep cross-surface snapshots fresh as the user steps across rows or
        # as background pollers deliver new Bonjour/BLE/connection updates.
        self._latest_mdns = list(getattr(self.app, "_latest_mdns", None) or ())
        self._latest_ble = list(getattr(self.app, "_latest_ble", None) or ())
        self._latest_connection = getattr(self.app, "_latest_connection", None)
        # Refresh the LAN cross-reference too — arrow-key navigation
        # walks the user to a different host's services, and the
        # `LAN host` section needs to follow.
        lookup = getattr(self.app, "_bonjour_lan_host_for", None)
        if callable(lookup):
            try:
                self._lan_host = lookup(new_device)
            except Exception:
                pass
        try:
            body = self.query_one("#bonjour-detail-content", Static)
        except Exception:
            return
        body.update(self._render_body())
        self._update_title()
        if changed:
            try:
                self.query_one("#bonjour-detail-scroll", VerticalScroll).scroll_to(y=0, animate=False)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render_body(self) -> Text:
        out = Text()
        self._section_identity(out)
        if self._other_services_has_data():
            out.append("\n")
            self._section_other_services(out)
        out.append("\n")
        self._section_network(out)
        # LAN cross-reference sits between Network and Cross-surface
        # — the LAN side knows MAC + OUI vendor + device class for
        # this same IP, and Bonjour announcements never carry those.
        # Rendered only when the App supplied a LANHost match.
        if self._lan_host is not None:
            out.append("\n")
            self._section_lan_cross_ref(out)
        # Cross-surface section sits between LAN and TXT — by the
        # time the user has scanned the host's addresses + LAN
        # cross-ref they are primed to read "yep, that's the local
        # Mac" / "also a BLE peer at -53 dBm" without yet wading
        # into TXT records.
        if self._cross_surface_has_data():
            out.append("\n")
            self._section_cross_surface(out)
        if self._device.txt:
            out.append("\n")
            self._section_txt(out)
        out.append("\n")
        self._section_activity(out)
        return out

    def _label(self, out: Text, name: str, value: str | None,
               *, label_w: int = 16) -> None:
        out.append("  " + pad_cells(name, label_w) + "  ", style="dim")
        if value is None or value == "":
            out.append(t("—") + "\n", style="dim italic")
        else:
            out.append(value + "\n", style="white")

    def _heading(self, out: Text, label: str) -> None:
        out.append(label + "\n", style="bold cyan")

    def _section_identity(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Identity"))
        instance = _strip_service_suffix(d.name or "", d.service_type)
        self._label(out, t("instance"), instance or d.name)
        self._label(out, t("service type"), d.service_type)
        if d.category:
            # service_category() already returns a translation-key-friendly
            # string (e.g. "AirPlay audio"); pass through t() so the ZH
            # catalog maps it. Falls through to the raw category when no
            # translation exists.
            self._label(out, t("category"), t(d.category))
        # Append ` · via <trace>` to the vendor row when the resolver
        # recorded which step won. Trace is None on devices whose
        # vendor itself is None (no chain step matched) and on
        # `BonjourDevice` instances built directly without going
        # through `resolve_vendor_with_trace` (test fixtures); both
        # cases keep the row clean.
        trace = getattr(d, "vendor_trace", None)
        if d.vendor and trace:
            self._label(out, t("vendor"), f"{d.vendor}  ·  {t('via {trace}', trace=trace)}")
        else:
            self._label(out, t("vendor"), d.vendor)

    # -------- Other services on this host --------

    def _other_services(self) -> list:
        """Walk `latest_mdns` for other `BonjourDevice`s on the same
        host as this device. "Same host" prefers literal host match,
        falling back to shared addresses when host is None on either
        side.
        """
        d = self._device
        if not self._latest_mdns:
            return []
        this_host = (d.host or "").rstrip(".").lower()
        this_addrs = set(d.addresses or ())
        out = []
        for other in self._latest_mdns:
            # Skip the device itself.
            if (other.service_type == d.service_type
                    and other.name == d.name):
                continue
            other_host = (other.host or "").rstrip(".").lower()
            if this_host and other_host and this_host == other_host:
                out.append(other)
                continue
            # Fall-back: addresses overlap (covers anonymous hosts).
            if this_addrs and other.addresses:
                if this_addrs & set(other.addresses):
                    out.append(other)
        # Newest-first so the most recently announced peer surfaces first.
        out.sort(key=lambda o: o.last_seen, reverse=True)
        return out

    def _other_services_has_data(self) -> bool:
        return bool(self._other_services())

    def _section_other_services(self, out: Text) -> None:
        self._heading(out, t("Other services on this host"))
        now = datetime.now(self._device.last_seen.tzinfo)
        for other in self._other_services():
            label = t(other.category) if other.category else other.service_type
            ago = (now - other.last_seen).total_seconds()
            self._label(
                out, label,
                f"{_format_duration_short(ago)} {t('ago')}",
            )

    # -------- Cross-surface correlation --------
    #
    # Three rules applied in priority order. Each rule is independent
    # — none short-circuits, so a host that's both "local Mac" AND
    # has a matching BLE deviceid would render both lines. Order of
    # evaluation matters only for stability of the rendered output.

    def _cross_surface_local_mac_line(self) -> str | None:
        """Rule 1: the announced IPv4 matches the Mac's own IP, OR
        the announced IPv6 link-local matches. Either says "this
        host is you." Most actionable on Apple ecosystem because
        the user's own Mac is the noisiest mDNS source on the link.
        """
        if self._latest_connection is None or not self._device.addresses:
            return None
        own_ip = getattr(self._latest_connection, "ip_address", None)
        if not own_ip:
            return None
        # The Bonjour announce always carries the host's own IP(s).
        # Whether or not the Mac's interface IP is in `addresses`
        # depends on what zeroconf decided to announce; matching even
        # one is enough.
        for addr in self._device.addresses:
            if addr == own_ip:
                return t("local Mac (this host is you)")
        return None

    def _cross_surface_ble_via_deviceid(self) -> str | None:
        """Rule 2: the device's ``deviceid`` TXT carries a MAC; that
        MAC appears as bytes inside any BLE peripheral's manufacturer
        data. Some accessories (printers, IoT hubs) embed their own
        MAC into the manufacturer payload; Apple devices use RPA and
        almost never do. Opportunistic — rarely fires in practice,
        but cheap to check.
        """
        mac = self._device.txt.get("deviceid")
        if not mac or not self._latest_ble:
            return None
        # Canonical-form 17-char MAC; same gate `mdns_txt_decoders`
        # applies. Reject anything that doesn't look like one rather
        # than risk a coincidental 12-hex-char match.
        parts = mac.split(":")
        if len(parts) != 6 or any(len(p) != 2 for p in parts):
            return None
        mac_hex = "".join(parts).lower()
        # Scan each BLE row's manufacturer_hex for the MAC bytes.
        for ble in self._latest_ble:
            man_hex = getattr(ble, "manufacturer_hex", None)
            if not man_hex:
                continue
            if mac_hex in man_hex.lower():
                # Prefer name / category / vendor for the rendered hint,
                # in that order — the user identifies BLE rows the same
                # way the panel does.
                label = (
                    getattr(ble, "name", None)
                    or getattr(ble, "type", None)
                    or getattr(ble, "vendor", None)
                    or "?"
                )
                rssi = getattr(ble, "rssi_dbm", None)
                rssi_str = f"{rssi} dBm" if rssi is not None else "—"
                return t(
                    "also on BLE as {label}  ·  {rssi}",
                    label=label, rssi=rssi_str,
                )
        return None

    def _cross_surface_ble_via_hostname(self) -> str | None:
        """Rule 3 (probabilistic, hedged): hostname matches an
        Apple naming pattern AND there's a nearby Apple-Proximity
        BLE advert. Names a "likely" same-device link without
        committing — the user knows the hedge.
        """
        host = self._device.host or ""
        if not host or not self._latest_ble:
            return None
        # The Bonjour vendor resolver's hostname-pattern step uses
        # the same `_NAME_PATTERN_VENDORS` table from ble.py. Reuse
        # it: if the host matches AND resolves to Apple, we're in
        # Apple territory; look for an Apple-Proximity-class BLE row.
        from ..mdns import _name_pattern_vendor
        bare = host.rstrip(".").split(".", 1)[0]
        host_vendor = _name_pattern_vendor(bare)
        if host_vendor != "Apple, Inc.":
            return None
        # Apple BLE adverts of interest carry these `type` labels
        # (see _proximity_category_label in ble.py). Treat all of
        # them as Apple-Proximity-class for correlation purposes.
        APPLE_PROX = {
            "Nearby Info", "Nearby Action", "Handoff", "Apple Proximity",
        }
        for ble in self._latest_ble:
            t_field = getattr(ble, "type", None)
            if t_field in APPLE_PROX:
                short_id = getattr(ble, "identifier", "?")[:8]
                return t(
                    "likely the same device as BLE row {id}",
                    id=short_id,
                )
        return None

    def _cross_surface_lines(self) -> list[str]:
        out: list[str] = []
        for line in (
            self._cross_surface_local_mac_line(),
            self._cross_surface_ble_via_deviceid(),
            self._cross_surface_ble_via_hostname(),
        ):
            if line:
                out.append(line)
        return out

    def _cross_surface_has_data(self) -> bool:
        return bool(self._cross_surface_lines())

    def _section_cross_surface(self, out: Text) -> None:
        self._heading(out, t("Cross-surface"))
        lines = self._cross_surface_lines()
        # Single-line section per match; no field-label-style row.
        for line in lines:
            out.append("  " + line + "\n", style="white")

    def _section_lan_cross_ref(self, out: Text) -> None:
        """Surface MAC / OUI vendor / device class / TTL / NBNS / UPnP
        for the LAN host whose IPv4 matches this Bonjour device.

        Pulls every field the LAN side has but Bonjour announcements
        don't carry. Symmetric to the Bonjour-into-LAN enrichment
        already done by `lan.py:_build_bonjour_index`.
        """
        h = self._lan_host
        if h is None:
            return
        self._heading(out, t("LAN host"))
        self._label(out, t("MAC"), h.mac)
        # Render the OUI-resolved vendor in the modal's full form.
        # Bonjour's own vendor field (from `mdns.resolve_vendor`) may
        # already display in the Identity section above with a
        # name-pattern guess; this row carries the IEEE-registered
        # name from the OUI lookup.
        vendor_display = h.vendor or t("(unknown)")
        self._label(out, t("vendor (OUI)"), vendor_display)
        if h.device_class:
            self._label(out, t("class"), t(h.device_class))
        if h.ttl is not None:
            ttl_klass = h.ttl_class
            # Suppress class label for gateways (matches the LAN
            # detail modal's convention; CN routers' TTL=128 reading
            # as "windows" is misleading).
            show_klass = ttl_klass and not h.is_gateway
            ttl_text = (
                f"{h.ttl} ({t(ttl_klass)})" if show_klass else str(h.ttl)
            )
            self._label(out, t("TTL"), ttl_text)
        # Active-discovery fields the LAN side captured via NBNS /
        # SSDP / UPnP. Rendered only when populated.
        if h.nbns_name:
            self._label(out, t("NBNS"), h.nbns_name)
        if h.upnp_server:
            self._label(out, t("UPnP server"), h.upnp_server)
        if h.upnp_model:
            self._label(out, t("Model"), h.upnp_model)
        elif h.upnp_friendly_name:
            self._label(out, t("Model"), h.upnp_friendly_name)

    def _section_network(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Network"))
        # Show host with explicit `.local` suffix when it's there — the
        # list view strips it for density, but in the modal the user is
        # reading detail, so spelling it out is the right call.
        host = (d.host or "").rstrip(".")
        self._label(out, t("host"), host or None)
        self._label(out, t("port"),
                    str(d.port) if d.port is not None else None)
        if d.addresses:
            # Sort IPv4 before IPv6 — IPv4 colons-vs-dots are easier
            # for users to skim at a glance.
            ipv4 = [a for a in d.addresses if ":" not in a]
            ipv6 = [a for a in d.addresses if ":" in a]
            first = True
            for addr in ipv4 + ipv6:
                self._label(
                    out, t("addresses") if first else "", addr,
                )
                first = False
        else:
            self._label(out, t("addresses"), None)

    def _section_txt(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("TXT records") + f"  ({len(d.txt)})")
        # Decoded — well-known keys (model / osxvers / srcvers /
        # deviceid / …) come out first as named friendly fields. The
        # decoded set lives in `mdns_txt_decoders.py`; each decoder
        # abstains rather than raises on malformed input.
        from ..mdns_txt_decoders import decode_txt_with_keys
        decoded, skip = decode_txt_with_keys(d.txt)
        if decoded:
            for label, value in decoded:
                self._label(out, t(label), value, label_w=20)
            out.append("\n")
        # Raw — every TXT key the decoder set didn't claim, sorted
        # alphabetically. Decoded keys are deliberately omitted here
        # so the user doesn't see the same data twice.
        for k in sorted(d.txt.keys()):
            if k in skip:
                continue
            v = d.txt[k]
            if len(v) > 60:
                # Fold opaque blob values to keep the modal scannable.
                # The hex preview gives a forensic anchor without
                # printing 256 chars of base64-looking goo.
                payload_bytes = len(v.encode("utf-8", errors="replace"))
                hex_preview = v.encode("utf-8", errors="replace")[:16].hex()
                rendered = (
                    t("<{n}-byte payload>", n=payload_bytes)
                    + f"  {hex_preview}… ({t('hex')})"
                )
            else:
                rendered = v or t("(empty)")
            self._label(out, k, rendered, label_w=20)

    def _section_activity(self, out: Text) -> None:
        d = self._device
        self._heading(out, t("Activity"))
        now = datetime.now(d.last_seen.tzinfo)
        first_ago = (now - d.first_seen).total_seconds()
        last_ago = (now - d.last_seen).total_seconds()
        self._label(out, t("first seen"),
                    f"{_format_duration_short(first_ago)} {t('ago')}")
        self._label(out, t("last seen"),
                    f"{_format_duration_short(last_ago)} {t('ago')}")


class LANDetailScreen(ModalScreen):
    """Detail view for a single LAN host (one row in the LAN panel).

    Renders Identity / Network / Bonjour services / Activity
    sections. ``up`` / ``down`` while open advance the underlying
    LAN panel's selection and re-render the modal body, the same way
    BonjourDetailScreen does.
    """

    BINDINGS = [
        Binding("escape,i,q", "app.pop_screen", t("Close")),
        Binding("p", "ping_host", t("Ping")),
        Binding("s", "scan_ports", t("Ports")),
        Binding("w", "send_wol", t("WoL")),
        Binding("t", "cycle_trust", t("Trust")),
    ]

    DEFAULT_CSS = scrollable_modal_css("LANDetailScreen", "lan-detail", width=100)

    def __init__(
        self,
        *,
        host,
        familiarity=None,
        allowed_subnet: str | None = None,
    ) -> None:
        super().__init__()
        self._host = host
        self._familiarity = familiarity
        self._allowed_subnet = allowed_subnet
        self._action_status: str | None = None
        self._action_style: str = "cyan"
        self._action_seq: int = 0

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="lan-detail-content")
        footer = Static(
            Text(
                t("↑/↓ prev/next · p ping · s ports · w WoL · t trust · Esc / i to close"),
                style="dim",
            ),
            id="lan-detail-footer",
        )
        yield Vertical(
            VerticalScroll(body, id="lan-detail-scroll"),
            footer,
            id="lan-detail-box",
        )

    def _refresh_body(self) -> None:
        try:
            body = self.query_one("#lan-detail-content", Static)
        except Exception:
            return
        body.update(self._render_body())

    def _host_key(self) -> str | None:
        mac = getattr(self._host, "mac", None)
        return f"lan:{mac.lower()}" if isinstance(mac, str) and mac else None

    def action_cycle_trust(self) -> None:
        fam = self._familiarity
        key = self._host_key()
        if fam is None or key is None:
            self._action_status = t("Trust state unavailable for this host")
            self._action_style = "yellow"
            self._refresh_body()
            return
        cur = fam.trust_state_for(key)
        order = ("unconfirmed", "confirmed", "suspicious")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "confirmed"
        fam.set_trust_state(key, nxt, kind="lan")
        fam.flush()
        self._action_seq += 1
        self._action_status = t("Trust state updated: {state}", state=t(nxt))
        self._action_style = "green" if nxt == "confirmed" else ("red" if nxt == "suspicious" else "yellow")
        self._refresh_body()

    def action_send_wol(self) -> None:
        from ..lan_actions import send_wol

        self._action_seq += 1
        mac = getattr(self._host, "mac", None)
        if not mac or getattr(self._host, "is_randomised_mac", False):
            self._action_status = t("Wake-on-LAN requires a non-randomised unicast MAC")
            self._action_style = "yellow"
            self._refresh_body()
            return
        try:
            send_wol(mac)
        except (ValueError, OSError) as exc:
            self._action_status = t("Wake-on-LAN failed: {err}", err=t(str(exc)))
            self._action_style = "red"
        else:
            self._action_status = t("Wake-on-LAN magic packet sent to {mac}", mac=mac)
            self._action_style = "green"
        self._refresh_body()

    def action_ping_host(self) -> None:
        ip = getattr(self._host, "ip", None)
        if not ip:
            return
        self._action_seq += 1
        seq = self._action_seq
        self._action_status = t("Pinging {ip}…", ip=ip)
        self._action_style = "dim"
        self._refresh_body()

        async def _do_ping(target_ip: str = ip, expected_seq: int = seq) -> None:
            from ..lan_actions import quick_ping

            try:
                res = await quick_ping(target_ip)
            except Exception as exc:
                if self._action_seq != expected_seq:
                    return
                self._action_status = t("Ping failed: {err}", err=t(str(exc)))
                self._action_style = "red"
            else:
                if self._action_seq != expected_seq:
                    return
                if res.ok > 0 and res.avg_ms is not None:
                    self._action_status = t(
                        "Ping {ip}: {ok}/{total} replied · avg {avg:.1f} ms",
                        ip=target_ip,
                        ok=res.ok,
                        total=res.total,
                        avg=res.avg_ms,
                    )
                    self._action_style = "green"
                else:
                    self._action_status = t(
                        "Ping {ip}: 0/{total} replied (unreachable)",
                        ip=target_ip,
                        total=res.total,
                    )
                    self._action_style = "yellow"
            if self.is_mounted and getattr(self._host, "ip", None) == target_ip:
                self._refresh_body()

        self.run_worker(
            _do_ping(),
            exclusive=True,
            group="lan-detail-action",
            name="lan-detail-ping",
        )

    def action_scan_ports(self) -> None:
        ip = getattr(self._host, "ip", None)
        if not ip:
            return
        self._action_seq += 1
        seq = self._action_seq
        subnet_fn = getattr(self.app, "_active_lan_subnet", None)
        if callable(subnet_fn):
            self._allowed_subnet = subnet_fn()
        subnet = self._allowed_subnet
        self._action_status = t("Scanning common ports on {ip}…", ip=ip)
        self._action_style = "dim"
        self._refresh_body()

        async def _do_scan(
            target_ip: str = ip,
            allowed: str | None = subnet,
            expected_seq: int = seq,
        ) -> None:
            from ..lan_actions import scan_common_ports

            try:
                found = await scan_common_ports(target_ip, allowed_subnet=allowed)
            except Exception as exc:
                if self._action_seq != expected_seq:
                    return
                raw_msg = str(exc)
                if raw_msg.startswith("port scan refused: "):
                    raw_msg = raw_msg[len("port scan refused: "):]
                err_text = (
                    t("target outside active private LAN")
                    if "outside active private LAN" in raw_msg
                    else t(raw_msg)
                )
                self._action_status = t("Port scan refused: {err}", err=err_text)
                self._action_style = "red"
            else:
                if self._action_seq != expected_seq:
                    return
                if found:
                    summary = ", ".join(f"{p.port}/{p.service}" for p in found)
                    self._action_status = t(
                        "Open ports on {ip}: {ports}", ip=target_ip, ports=summary,
                    )
                    self._action_style = "cyan"
                else:
                    self._action_status = t(
                        "No common ports open on {ip}", ip=target_ip,
                    )
                    self._action_style = "dim"
            if self.is_mounted and getattr(self._host, "ip", None) == target_ip:
                self._refresh_body()

        self.run_worker(
            _do_scan(),
            exclusive=True,
            group="lan-detail-action",
            name="lan-detail-ports",
        )

    def on_mount(self) -> None:
        self._update_title()

    def _update_title(self) -> None:
        h = self._host
        head = (
            h.bonjour_name
            or getattr(h, "upnp_friendly_name", None)
            or getattr(h, "nbns_name", None)
            or h.hostname
            or h.ip
        )
        self.query_one("#lan-detail-box").border_title = (
            t("LAN host") + "  ·  " + head
        )

    def sync_to_app_selection(self) -> None:
        """Re-render against the App's latest LAN selection so the
        arrow keys walk through the table with the modal tracking."""
        mac = getattr(self.app, "_lan_selected_mac", None)
        if mac is None:
            return
        lookup = getattr(self.app, "_lan_lookup", None)
        if lookup is None:
            return
        host = lookup(mac)
        if host is None:
            return
        changed = host.mac != self._host.mac
        self._host = host
        subnet_fn = getattr(self.app, "_active_lan_subnet", None)
        if callable(subnet_fn):
            self._allowed_subnet = subnet_fn()
        if changed:
            self._action_seq += 1
            self._action_status = None
        self._update_title()
        try:
            body = self.query_one("#lan-detail-content", Static)
        except Exception:
            return
        body.update(self._render_body())
        if changed:
            try:
                self.query_one("#lan-detail-scroll", VerticalScroll).scroll_to(y=0, animate=False)
            except Exception:
                pass

    def _render_body(self) -> Group:
        h = self._host
        rows: list[Text] = []

        # Identity section.
        rows.append(Text(t("Identity"), style="bold"))
        key = self._host_key()
        saved_alias = (
            self._familiarity.alias_for(key)
            if self._familiarity is not None and key is not None
            else None
        )
        saved_trust = (
            self._familiarity.trust_state_for(key)
            if self._familiarity is not None and key is not None
            else None
        )
        if saved_alias:
            rows.append(_kv_line(t("Alias"), saved_alias))
        rows.append(_kv_line(
            t("Name"),
            h.bonjour_name
            or getattr(h, "upnp_friendly_name", None)
            or getattr(h, "nbns_name", None)
            or h.hostname
            or t("—"),
        ))
        if saved_trust:
            rows.append(_kv_line(t("Trust"), t(saved_trust)))
        # Class row appears only when the classifier resolved something.
        # The class string itself is i18n-passed at render time so the
        # ZH catalog can translate `tv` → `电视` etc.
        device_class = getattr(h, "device_class", None)
        if device_class:
            rows.append(_kv_line(t("Class"), t(device_class)))
        if h.vendor:
            rows.append(_kv_line(t("Vendor"), h.vendor))
            # When normalization changed the IEEE registry name (most
            # rows do), surface the raw form on a dim continuation
            # line so the user can reconcile odd normalisations.
            vendor_raw = getattr(h, "vendor_raw", None)
            if vendor_raw and vendor_raw != h.vendor:
                stripped_raw = re.sub(
                    r"(?:,?\s+(?:inc|llc|ltd|corp|corporation|co\.?,?\s*ltd|gmbh|s\.a\.|b\.v\.))+\.?$",
                    "",
                    vendor_raw.strip(),
                    flags=re.IGNORECASE,
                ).strip()
                if stripped_raw.lower() != h.vendor.strip().lower():
                    cont = Text()
                    cont.append(pad_cells("", 14), style="bold dim")
                    cont.append("  ")
                    cont.append(vendor_raw, style="dim")
                    rows.append(cont)
        elif h.is_randomised_mac:
            rows.append(_kv_line(t("Vendor"), t("(random MAC)")))
        else:
            rows.append(_kv_line(t("Vendor"), t("(unknown)")))
        # Model row in the Identity section. Source priority:
        # 1. Apple `bonjour_model` (e.g. `Mac14,2`) — Apple's own
        #    product code from mDNS TXT records, the highest-fidelity
        #    signal. We resolve via `mdns_txt_decoders._APPLE_MODELS`
        #    to a friendly name like `MacBook Air 13-inch (M2, 2022)`
        #    and parenthesise the raw code so the user can match
        #    Apple's published identifier tables externally.
        # 2. UPnP `<modelName>` (cleanest non-Apple manufacturer
        #    string).
        # 3. UPnP `<friendlyName>` (usually brand + product, e.g.
        #    `Living Room TV (Hisense 75U7K)`).
        # Row is omitted when no source has a value.
        bonjour_model_code = getattr(h, "bonjour_model", None)
        upnp_model = getattr(h, "upnp_model", None)
        upnp_friendly = getattr(h, "upnp_friendly_name", None)
        model_text: str | None = None
        if bonjour_model_code:
            from ..mdns_txt_decoders import _APPLE_MODELS
            friendly = _APPLE_MODELS.get(bonjour_model_code)
            if friendly:
                model_text = f"{friendly} ({bonjour_model_code})"
            else:
                model_text = bonjour_model_code
        elif upnp_model:
            model_text = upnp_model
        elif upnp_friendly:
            model_text = upnp_friendly
        if model_text:
            rows.append(_kv_line(t("Model"), model_text))
        if h.is_self:
            rows.append(_kv_line(t("Role"), t("this Mac")))
        elif h.is_gateway:
            rows.append(_kv_line(t("Role"), t("gateway")))

        # Network section.
        now = datetime.now(timezone.utc)
        rows.append(Text(""))
        rows.append(Text(t("Network"), style="bold"))
        rows.append(_kv_line(t("IP"), h.ip))
        rows.append(_kv_line(t("MAC"), h.mac))
        if h.hostname:
            rows.append(_kv_line(t("Reverse DNS"), h.hostname))
        if h.last_rtt_ms is not None:
            rows.append(_kv_line(
                t("Latency"), f"{h.last_rtt_ms:.1f} ms",
            ))
        ttl_val = getattr(h, "ttl", None)
        if ttl_val is not None:
            ttl_klass = getattr(h, "ttl_class", None)
            # Suppress the parenthesised class label for the
            # gateway. CN consumer routers (H3C / Huawei / some
            # TP-Link firmwares) ship with TTL=128 and would
            # render as `TTL 128 (windows)` — accurate per the
            # heuristic but visually misleading. Per the
            # 2026-05-23 tui-audit (iteration 7), suppress for
            # gateways only; non-gateway rows keep the class
            # as a useful OS-family signal.
            show_klass = ttl_klass and not h.is_gateway
            ttl_text = (
                f"{ttl_val} ({t(ttl_klass)})" if show_klass else str(ttl_val)
            )
            rows.append(_kv_line(t("TTL"), ttl_text))
        rows.append(_kv_line(
            t("Reachable"),
            _format_reachable(h.last_reachable_at, now),
        ))

        # Bonjour services section — always rendered so the user
        # sees this channel was checked; placeholder when empty.
        rows.append(Text(""))
        rows.append(Text(t("Bonjour services"), style="bold"))
        if h.bonjour_services:
            for cat in h.bonjour_services:
                rows.append(Text("  · " + t(cat), style="white"))
        else:
            rows.append(Text(
                "  " + t("(no Bonjour services)"),
                style="dim italic",
            ))

        # Active discovery section — NBNS / UPnP enrichments captured
        # by the Phase 2 active-probe layer. Always-rendered (so the
        # user can tell at a glance whether probing has run for this
        # host); a placeholder takes the slot when no field is set.
        nbns_name = getattr(h, "nbns_name", None)
        upnp_server = getattr(h, "upnp_server", None)
        rows.append(Text(""))
        rows.append(Text(t("Active discovery"), style="bold"))
        if any((nbns_name, upnp_server, upnp_friendly, upnp_model)):
            if nbns_name:
                rows.append(_kv_line(t("NBNS"), nbns_name))
            if upnp_server:
                rows.append(_kv_line(t("UPnP server"), upnp_server))
            if upnp_friendly:
                rows.append(_kv_line(t("Friendly name"), upnp_friendly))
            # Show the UPnP modelName here too — duplicated with the
            # Identity row when both are set, but the explicit
            # `Model:` here documents the source. Skip when both
            # fields collapse to the same string.
            if upnp_model and upnp_model != model_text:
                rows.append(_kv_line(t("Model"), upnp_model))
        else:
            rows.append(Text(
                "  " + t("(not probed)"),
                style="dim italic",
            ))

        # Activity section.
        rows.append(Text(""))
        rows.append(Text(t("Activity"), style="bold"))
        first_ago = (now - h.first_seen).total_seconds()
        last_ago = (now - h.last_seen).total_seconds()
        rows.append(_kv_line(
            t("First seen"), _format_duration_short(first_ago) + t(" ago"),
        ))
        rows.append(_kv_line(
            t("Last seen"), _format_duration_short(last_ago) + t(" ago"),
        ))
        if self._action_status:
            rows.append(Text(""))
            rows.append(Text(t("Actions"), style="bold"))
            rows.append(Text("  " + self._action_status, style=self._action_style))
        return Group(*rows)


_PROBE_CONSENT_COOLDOWN_S = 2.0


class LANProbeConsentScreen(ModalScreen):
    """Public-scene one-shot consent modal for active LAN probing.

    Opened by uppercase ``P`` when active scene is ``public`` and
    ``DITING_LAN_PROBE`` is unset (i.e. probing is currently off).
    Enumerates the packets that will be sent and the consequences;
    confirms via ``y`` after a 2-second cooldown that defeats
    muscle-memory press-through.

    On confirm:

    1. Append a ``LANActiveProbeConsentedEvent`` to the JSONL log.
    2. Set the poller's ``_one_shot_probe_armed = True`` flag.
    3. Call ``poller.force_now()`` to trigger an immediate sweep.
    4. Close the modal.

    See `openspec/changes/expand-lan-identification/design.md` D3 /
    D12 for the design rationale, and the spec delta under
    `specs/lan-inventory/spec.md` for the requirement text.
    """

    BINDINGS = [
        Binding("escape", "app.pop_screen", t("Cancel")),
        Binding("q", "app.pop_screen", t("Cancel")),
        Binding("n", "app.pop_screen", t("Cancel")),
        Binding("y", "confirm", t("Confirm")),
    ]

    DEFAULT_CSS = dialog_modal_css("LANProbeConsentScreen", "lan-probe", width=78, border_color="$warning", max_height="80%", footer_height="1")

    def __init__(self, *, scene: str, ssid: str | None) -> None:
        super().__init__()
        self._scene = scene
        self._ssid = ssid
        self._opened_at: float | None = None
        # Wall-clock used for the cooldown; set in on_mount. We use
        # the asyncio loop time so the cooldown reflects time since
        # the modal mounted, not since this object was instantiated.

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="lan-probe-body")
        footer = Static(self._render_footer(), id="lan-probe-footer")
        yield Vertical(body, footer, id="lan-probe-box")

    def on_mount(self) -> None:
        import asyncio as _asyncio
        try:
            self._opened_at = _asyncio.get_event_loop().time()
        except RuntimeError:
            self._opened_at = 0.0
        self.query_one("#lan-probe-box").border_title = t("Active LAN probing")
        # Refresh the footer once the cooldown elapses so the user
        # sees the affordance flip from "wait 2s" to "y probe now".
        self.set_timer(
            _PROBE_CONSENT_COOLDOWN_S, self._refresh_footer,
        )

    def _refresh_footer(self) -> None:
        try:
            footer = self.query_one("#lan-probe-footer", Static)
        except Exception:
            return
        footer.update(self._render_footer())
        # Guard against sub-millisecond timer jitter: if the one-shot timer
        # fired just shy of `_PROBE_CONSENT_COOLDOWN_S`, schedule a tiny
        # follow-up so the affordance never stays stuck on `[ wait 2s ]`.
        if not self._cooldown_elapsed() and self._opened_at is not None:
            import asyncio as _asyncio
            try:
                elapsed = _asyncio.get_event_loop().time() - self._opened_at
            except RuntimeError:
                elapsed = _PROBE_CONSENT_COOLDOWN_S
            remaining = max(0.05, _PROBE_CONSENT_COOLDOWN_S - elapsed + 0.02)
            self.set_timer(remaining, self._refresh_footer)

    def _render_body(self) -> Group:
        ssid_display = self._ssid if self._ssid else t("(disassociated)")
        rows: list[Text] = []
        rows.append(_kv_line(t("Scene:"), self._scene))
        rows.append(_kv_line(t("Network:"), ssid_display))
        rows.append(Text(""))
        rows.append(Text(
            t("Active probing sends UDP packets to OTHER hosts on this network:"),
            style="white",
        ))
        rows.append(Text("  · NBNS UDP 137 unicast", style="dim"))
        rows.append(Text("  · SSDP M-SEARCH UDP 1900 multicast", style="dim"))
        rows.append(Text("  · mDNS UDP 5353 multicast", style="dim"))
        rows.append(Text(""))
        rows.append(Text(
            t("On a public network you accept that:"),
            style="bold yellow",
        ))
        rows.append(Text(
            "  · " + t("other guests' devices receive your probes"),
            style="yellow",
        ))
        rows.append(Text(
            "  · " + t("hotel / airport IDS may flag this as scanning"),
            style="yellow",
        ))
        rows.append(Text(
            "  · " + t("captive portals may rate-limit or disconnect"),
            style="yellow",
        ))
        rows.append(Text(""))
        rows.append(Text(
            t("One-shot probe. Re-confirm next time."),
            style="dim italic",
        ))
        return Group(*rows)

    def _cooldown_elapsed(self) -> bool:
        if self._opened_at is None:
            return False
        try:
            import asyncio as _asyncio
            now = _asyncio.get_event_loop().time()
        except RuntimeError:
            return True
        return (now - self._opened_at) >= _PROBE_CONSENT_COOLDOWN_S

    def _render_footer(self) -> Text:
        line = Text()
        line.append("[ " + t("esc cancel") + " ]", style="reverse dim")
        line.append("   ")
        if self._cooldown_elapsed():
            line.append(
                "[ " + t("y probe now") + " ]", style="reverse bold",
            )
        else:
            line.append("[ " + t("wait 2s") + " ]", style="dim")
        return line

    def action_confirm(self) -> None:
        """y-key handler. Silent no-op when the 2 s cooldown hasn't
        elapsed (defeats muscle-memory press-through)."""
        if not self._cooldown_elapsed():
            return
        # Hand off to the App to actually fire the probe + log the
        # consent event. Keeps state mutation off the modal class.
        callback = getattr(self.app, "_consent_one_shot_lan_probe", None)
        if callable(callback):
            try:
                callback(scene=self._scene, ssid=self._ssid)
            except Exception:
                # The hand-off must not raise out of a key handler —
                # the modal still closes either way.
                pass
        self.app.pop_screen()

