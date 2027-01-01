"""Informational & companion modal screens (Help, Events, Basics, Companion)."""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

from rich.console import Group
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.widgets import Static

from ..daemon_pool import run_daemon
from ..environment import APBaseline
from ..events import BLEDeviceSeenEvent
from ..i18n import pad_cells, t
from ..network import NetworkInventory
from .event_formatters import (
    _CensusFold,
    _baseline_table,
    _event_format_line,
    _events_filter_match,
    _events_newest_first,
    _fold_at_launch_census,
    _format_ble_device_seen_event,
    _format_census_summary,
    _group_consecutive_ble_seen,
    _sigma_sparkline,
)
from .formatters import _format_presence_line
from .styles import scrollable_modal_css

class HelpScreen(ModalScreen):
    """Modal overlay that documents the tool, the bindings, and the
    project. Triggered by the '?' binding from DitingApp; dismissed
    by Esc or ? again.

    The content lives here rather than scattered around the README
    because at the moment a user reaches for help they want it in the
    terminal in front of them, not on a webpage.
    """

    BINDINGS = [
        Binding("escape,question_mark,q", "app.pop_screen", t("Close")),
    ]

    DEFAULT_CSS = scrollable_modal_css("HelpScreen", "help", width=84)

    def compose(self) -> ComposeResult:
        body, footer = _help_content()
        yield Vertical(
            VerticalScroll(
                Static(body, id="help-content"),
                id="help-scroll",
            ),
            Static(footer, id="help-footer"),
            id="help-box",
        )


def _help_content() -> tuple[Text, Text]:
    """Build the help dialog as ``(scrollable body, pinned footer)``.

    Returning the two parts separately lets the modal scroll the
    long body while keeping the close-hint visible on every screen
    size. OSC 8 link on the GitHub URL renders clickable in modern
    terminals; falls back to plain text where unsupported.

    Each section header and paragraph is fed through ``t()`` so the
    Chinese reader sees a complete translation rather than a mix of
    English structure and Chinese inserts. Single-character bindings
    (``q`` / ``p`` / ``r`` …) stay literal — translating them would
    detach the description from the actual key the user has to press.
    """
    body = Text(no_wrap=False)

    def section(title: str) -> None:
        body.append("\n" + title + "\n", style="bold yellow")

    def line(label: str, desc: str) -> None:
        body.append("  ")
        body.append(pad_cells(label, 6), style="bold")
        # Prepend a guaranteed separator: `pad_cells(..., 6)` is a MINIMUM
        # width, so a label that is 6 cells ("Events") or longer
        # ("enter / i") gets no trailing pad and the description would abut
        # it ("Eventsstrip", "enter / iinspect"). One leading space keeps a
        # gap for every label length.
        body.append(" " + desc + "\n")

    body.append("diting", style="bold cyan")
    body.append(
        t("  ·  macOS terminal listening post for Wi-Fi, BLE, link\n"
          "     health, and the RF environment.\n"),
        style="dim",
    )

    section(t("What you get"))
    body.append(t(
        "  Live view of which AP / BSSID you're on, the BSSIDs around\n"
        "  you, connection latency / loss / jitter to the gateway and\n"
        "  WAN, an RSSI-variance environment monitor, and a deep BLE\n"
        "  device list — everything macOS hides from its own Wi-Fi\n"
        "  menu plus the diagnostic surfaces it never exposed.\n"
    ))

    section(t("Panels"))
    line(t("Conn."), t("current AP, signal bar, link / IP / radio details"))
    line(t("Scan"),  t("every BSSID in range, grouped by physical AP"))
    line(t("Diag."), t("Link (gateway / WAN latency, loss, jitter) and"))
    body.append(" " * 8 + t("Environment (RSSI σ across nearby APs)\n"))
    line(t("Nearby"), t("BSSIDs near you, BLE devices, Bonjour services, or LAN hosts (cycle: n)"))
    line(t("Events"), t("strip at the bottom; full browser via m"))

    section(t("Bindings"))
    line("q", t("quit"))
    line("p", t("pause / resume polling"))
    line("r", t("force a rescan now (CoreWLAN ~5 s throttle still applies)"))
    line("s", t("cycle sort: Wi-Fi (AP/signal), BLE (RSSI/seen/vendor/name), Bonjour (service/host)"))
    line("c", t("Wi-Fi view only: force re-roam (cycle Wi-Fi off/on so the"))
    body.append(" " * 8 + t("OS re-picks the strongest BSSID — fixes sticky associations)\n"))
    line("n", t("cycle Nearby view: Wi-Fi BSSIDs → BLE → Bonjour → LAN"))
    line("z", t("zoom — maximize the Nearby list panel (z or Esc restores)"))
    line("m", t("open the Events browser (filterable list, per-AP σ"))
    body.append(" " * 8 + t("baseline, last-hour σ sparkline)\n"))
    line("?", t("toggle this help"))
    line("b", t("open Wi-Fi / BLE basics glossary"))
    line("w", t("open 7-day network health, outage attribution & newcomer report"))
    line("k", t("open the companion pairing screen (forward events to a phone)"))
    # Cross-view list-row navigation. The bindings fire in Wi-Fi, BLE,
    # and Bonjour views — each action no-ops outside its panel, so the
    # same physical keys are safe to surface here as a single hint.
    # Listed in this help block because they don't show in the footer
    # (priority + show=False).
    line("↑/↓", t("list cursor — move selection up / down (Wi-Fi / BLE / Bonjour / LAN)"))
    line("enter / i", t("inspect the selected row (open detail modal)"))
    # Uppercase P — public-scene one-shot consent. Hidden from the
    # footer but listed here so users can find it.
    line("P", t(
        "LAN view, public scene only: open consent modal for a "
        "one-shot active probe (NBNS / SSDP / mDNS) — see below"
    ))

    section(t("Events modal (m)"))
    body.append(t(
        "  Filterable scroll of every event the dashboard has detected:\n"
        "  ROAM (AP switches), STIR (RF disturbance from σ baseline),\n"
        "  LATENCY / LOSS (link probe spikes), LINK / NET (associate /\n"
        "  disassociate / network change), BLE / BJ / LAN transitions,\n"
        "  plus the synthesized INSIGHT / THREAT rows (see below).\n"
        "  Use 1–8 / 0 to filter by category. Below the list: a\n"
        "  per-AP σ table summarising which APs are stable vs stirring,\n"
        "  plus a σ sparkline covering the trailing hour.\n"
    ))

    section(t("Insights & threats"))
    body.append(t(
        "  On top of the raw events above, diting watches the stream and\n"
        "  synthesizes what actually mattered, ranked so the ambient norm\n"
        "  stays quiet:\n"
        "    [INSIGHT]  operational findings — an unfamiliar device cluster\n"
        "               appearing nearby, repeated disconnects, packet loss,\n"
        "               latency without loss (jitter), AP band-steering.\n"
        "    [THREAT]   defensive-security findings (red) — evil-twin (same\n"
        "               SSID, different-vendor AP), deauth-storm (rapid\n"
        "               disconnects), follows-you (an unfamiliar device that\n"
        "               stayed with you across locations), security-downgrade\n"
        "               (a familiar SSID re-joined on a weaker cipher).\n"
        "  Each device/AP carries a familiarity class (first_time / occasional\n"
        "  / habitual / returning) so your everyday environment is suppressed\n"
        "  and only genuine change surfaces. With --notify, note / warn /\n"
        "  threat-level findings also raise a macOS notification (and forward\n"
        "  to a paired phone). Identity is keyed on authoritative signal\n"
        "  (payload / OUI / MAC), never a spoofable name.\n"
    ))

    section(t("BLE view"))
    body.append(t(
        "  Toggle with n. Two sections: Connected (system-paired\n"
        "  peripherals you're actively using — keyboards, AirPods, Magic\n"
        "  Trackpad) and Advertising (everything broadcasting nearby).\n"
        "  Vendor / device-class identification uses public Bluetooth SIG\n"
        "  data (manufacturer-IDs, GATT services, member UUIDs) plus\n"
        "  Apple Continuity protocol parsing for AirDrop / AirPods /\n"
        "  Watch pairing / Hotspot etc. RSSI is EMA-smoothed for the\n"
        "  sort key so the row order stops jiggling on packet jitter.\n"
    ))

    section(t("LAN view"))
    body.append(t(
        "  Toggle with n (fourth in the cycle). ARP + ICMP sweep of the\n"
        "  local /24, enriched with: multi-tier OUI lookup (MA-L / MA-M /\n"
        "  MA-S, longest-prefix wins), reverse DNS, Bonjour cross-ref,\n"
        "  NBNS Status Query, SSDP M-SEARCH, UPnP friendlyName + modelName,\n"
        "  active mDNS browse, ICMP TTL fingerprint. Each row carries a\n"
        "  one-word class (phone / laptop / tv / camera / smart-home /\n"
        "  printer / nas / gaming / speaker / router); `[new]` chip flags\n"
        "  hosts first seen within the last 24 h.\n\n"
        "  Active discovery (NBNS / SSDP / mDNS-meta) is scene-gated:\n"
        "  home / office / audit default on, public defaults off. The\n"
        "  env var DITING_LAN_PROBE=0|1 overrides; DITING_LAN_UPNP_FETCH=0\n"
        "  keeps M-SEARCH on but skips the HTTP fetch of LOCATION XML.\n"
        "  On public Wi-Fi, uppercase P opens a consent modal — confirm\n"
        "  with y after a 2-second cooldown to run ONE active-probe sweep\n"
        "  and write a lan_active_probe_consented JSONL event.\n"
    ))

    section(t("AP aliases (optional)"))
    body.append(t(
        "  Drop ./aps.yaml (next to aps.example.yaml in the cloned repo)\n"
        "  listing your APs by management MAC; diting renders friendly\n"
        "  names ('1F-bedroom') in place of MAC fragments ('?af:5e:a7').\n"
        "  Without the file the tool still works — every BSSID gets an\n"
        "  auto-cluster label like '?AB:CD:EF' so radios of the same\n"
        "  physical AP still group together.\n"
    ))

    section(t("Helper bundle"))
    body.append(t(
        "  macOS 14.4+ redacts SSID / BSSID in scan results unless the\n"
        "  caller has Location Services granted; CoreBluetooth refuses\n"
        "  to enter poweredOn for processes without Bluetooth grant. A\n"
        "  Terminal-launched Python CLI cannot earn either. The helper\n"
        "  is a tiny Swift .app bundle that can — diting auto-builds\n"
        "  it on first launch, opens it once so macOS shows the prompts,\n"
        "  and from then on shells out to the bundle for unredacted\n"
        "  scan data plus the BLE feed.\n\n"
        "  Build / grant: ./helper/build.sh, then\n"
        "    open helper/diting.app  (one-time, click Allow).\n"
        "  Leave the bundle in place; do NOT move it to /Applications/\n"
        "  (TCC keys grants by cdhash so a copy forces a re-grant).\n"
    ))

    section(t("Subcommands"))
    line(t("(no subcommand)"), t("launch the TUI dashboard (this view)"))
    line("status",       t("print current connection details and exit"))
    line("scan",         t("one-shot Wi-Fi / BLE / Bonjour / LAN scan"))
    line("stream",       t("headless JSONL events for long-runs / Home Assistant"))
    line("daemon",       t("manage the 24x7 background launchd sentinel"))
    line("report",       t("7-day network stability, fault attribution & newcomer report"))
    line("outages",      t("list recorded connectivity outages and merged uptime"))
    line("history",      t("browse unified historical outages, network, device & security events"))
    line("devices",      t("review online/7d devices & confirm or flag trust state"))
    line("checkup",      t("room privacy, hidden-camera & gateway security checkup"))
    line("troubleshoot", t("guided Wi-Fi diagnostics (zoom / slow / roam)"))
    line("calibrate",    t("record an empty-room σ baseline (default 300 s)"))
    line("analyze",      t("read a JSONL log and print rule-based insights"))
    line("replay",       t("replay a saved JSONL capture with filters"))
    line("companion",    t("manage diting-mobile pairing & remote camera"))
    line("capture",      t("manage detached background capture sessions"))
    line("setup",        t("drive & verify macOS helper permissions"))
    line("update",       t("check for and install the latest release"))

    section(t("Event log (--log) — TUI + monitor share the schema"))
    body.append(
        "  uv run diting --log                  # default: ./diting-YYYYMMDD-HHMMSS.jsonl\n"
        "  uv run diting --log ~/wifi.jsonl     # explicit path\n"
        "  DITING_LOG=auto diting            # env-var equivalent of bare --log\n"
        "  DITING_LOG=~/wifi.jsonl diting    # env-var explicit path\n",
        style="dim",
    )
    body.append(t(
        "\n"
        "  Adds a background JSONL writer to the normal TUI session.\n"
        "  Same event schema as `diting monitor`, append-mode, line-\n"
        "  buffered + flushed after every event — already-emitted events\n"
        "  survive Ctrl+C, kill, or even an unhandled traceback. Only a\n"
        "  kernel panic / power loss between an event and the next disk\n"
        "  sync window can drop something.\n"
        "\n"
        "  The schema is locale-stable (English keys / values regardless\n"
        "  of DITING_LANG) so log analysis scripts and AI consumers\n"
        "  do not break when you toggle the UI to Chinese. User-supplied\n"
        "  strings — SSID, AP names from aps.yaml — pass through as UTF-8\n"
        "  so a Chinese SSID like 咖啡馆 stays grep-able in the file.\n"
    ))

    section(t("monitor (headless event stream)"))
    body.append(
        "  uv run diting monitor [--out FILE] [--notify]\n"
        "                           [--gateway IP] [--wan IP]\n",
        style="dim",
    )
    body.append(t(
        "\n"
        "  Long-running JSONL stream — one event per line. No TUI, no\n"
        "  cursor movement, safe to redirect / pipe / tail. Events:\n"
        "    link_state    — associate / disassociate (BSSID, SSID)\n"
        "    roam          — band switch or inter-AP roam\n"
        "    rf_stir       — RSSI variance spike with confidence tag\n"
        "    latency_spike — gateway or WAN RTT above threshold\n"
        "    loss_burst    — gateway or WAN probe loss above threshold\n"
        "\n"
        "  Flags:\n"
        "    --out FILE    append JSONL to FILE (line-buffered) instead\n"
        "                  of stdout. Survives session disconnects.\n"
        "    --notify      raise a macOS Notification Centre alert when an\n"
        "                  anomaly fires (rf_stir / latency_spike /\n"
        "                  loss_burst) — and, in the TUI, when a note / warn /\n"
        "                  critical insight or threat fires. Per-(type, target)\n"
        "                  silence window (default 60 s; DITING_NOTIFY_SILENCE_S).\n"
        "                  rf_stir gated by DITING_NOTIFY_STIR_CONFIDENCE\n"
        "                  (high|medium|all, default high). Also valid on\n"
        "                  the default TUI subcommand: `diting --notify`.\n"
        "    --gateway IP  override gateway probe target. Default: the\n"
        "                  router IP from the active connection.\n"
        "    --wan IP      override WAN probe target. Default: the\n"
        "                  first non-gateway DNS server detected via\n"
        "                  SCDynamicStore. Probe is TCP/53 connect.\n"
        "\n"
        "  Examples:\n"
        "    diting monitor                              # to stdout\n"
        "    diting monitor --out ~/wifi.jsonl --notify  # daemon-ish\n"
        "    diting monitor --gateway 192.168.1.1 --wan 1.1.1.1\n"
        "\n"
        "  Tail-friendly: each line is a self-contained JSON object\n"
        "  with a top-level 'ts' (ISO-8601) and 'type'. Pipe through\n"
        "  jq for filtering: `tail -F wifi.jsonl | jq 'select(.type==\"roam\")'`\n"
    ))

    section(t("Tunables"))
    body.append(t(
        "  DITING_SCAN_INTERVAL=N        seconds between Wi-Fi scans,\n"
        "                                default 7. CoreWLAN throttles\n"
        "                                around 5 s; values below ~6\n"
        "                                yield empty scans. Min 3.\n"
        "  DITING_INVENTORY=path         override aps.yaml location.\n"
        "  DITING_HELPER=path            override helper.app path.\n"
        "  DITING_LANG=en|zh             override interface language.\n"
        "  DITING_LATENCY_WAN_TARGET=ip  override WAN probe target\n"
        "                                (default: auto-detected DNS).\n"
    ))

    footer = Text(no_wrap=True, overflow="crop")
    footer.append("─" * 68 + "\n", style="dim")
    footer.append(t("made by "), style="dim")
    footer.append("ccy", style="bold dim")
    footer.append("  ·  ", style="dim")
    footer.append(
        "github.com/chenchaoyi/diting",
        style="dim underline link https://github.com/chenchaoyi/diting",
    )
    footer.append("\n")
    footer.append(
        t("↑/↓/PgUp/PgDn to scroll  ·  Esc or ? to close"),
        style="dim italic",
    )
    return body, footer


class EventsScreen(ModalScreen):
    """Full-screen browser for the unified event ring buffer.

    Layout, top to bottom:

    1. Header line: ``Events (N)  filter: roam|stir|latency|loss|all``
    2. Newest-first scroll of every event in the buffer.
    3. Per-AP σ baseline mini-table (one row per non-ignored AP).
    4. Last-hour σ sparkline.
    5. Footer: filter + close hints.

    Bindings: ``m``/``Esc``/``q`` close. ``1`` filter to roam, ``2``
    stir, ``3`` latency+loss, ``4`` link, ``0`` clear filter.
    """

    BINDINGS = [
        Binding("escape,m,q", "app.pop_screen", t("Close")),
        Binding("0", "set_filter('all')", show=False),
        Binding("1", "set_filter('roam')", show=False),
        Binding("2", "set_filter('stir')", show=False),
        Binding("3", "set_filter('latency')", show=False),
        Binding("4", "set_filter('link')", show=False),
        Binding("5", "set_filter('ble')", show=False),
        Binding("6", "set_filter('bonjour')", show=False),
        Binding("7", "set_filter('lan')", show=False),
        Binding("8", "set_filter('insights')", show=False),
        Binding("enter,right", "toggle_census", show=False),
    ]

    DEFAULT_CSS = scrollable_modal_css("EventsScreen", "events", width=96)

    _VALID_FILTERS = frozenset({
        "all", "roam", "stir", "latency", "loss", "link",
        "ble", "bonjour", "lan", "insights",
    })

    def __init__(
        self,
        *,
        ring_snapshot: list[object],
        baselines: list[APBaseline],
        sigma_history: list[tuple[datetime, float]],
        initial_filter: str = "all",
    ) -> None:
        super().__init__()
        self._ring = ring_snapshot
        self._baselines = baselines
        self._sigma_history = sigma_history
        self._filter: str = (
            initial_filter if initial_filter in self._VALID_FILTERS else "all"
        )
        # At-launch census fold starts collapsed; Enter/→ toggles it.
        self._census_expanded: bool = False
        # WeakRef-style references — live Static widgets we re-render
        # when the filter changes.
        self._body: Static | None = None
        self._footer_static: Static | None = None

    def compose(self) -> ComposeResult:
        body = Static(self._render_body(), id="events-content")
        footer = Static(self._render_footer(), id="events-footer")
        self._body = body
        self._footer_static = footer
        # The body lives inside a VerticalScroll so a long ring buffer
        # (events, baseline rows, sparkline) gets a scrollbar instead
        # of being clipped at the modal's lower edge. The footer
        # stays pinned outside the scroller so the keymap hint is
        # always visible.
        yield Vertical(
            VerticalScroll(body, id="events-scroll"),
            footer,
            id="events-box",
        )

    def action_set_filter(self, mode: str) -> None:
        self._filter = mode if mode in self._VALID_FILTERS else "all"
        try:
            self.app._events_filter = self._filter
        except Exception:
            pass
        if self._body is not None:
            self._body.update(self._render_body())
        if self._footer_static is not None:
            self._footer_static.update(self._render_footer())

    def action_toggle_census(self) -> None:
        """Expand / collapse the at-launch census summary row. No-op
        when no census fold is present (the re-render simply produces
        the same body)."""
        self._census_expanded = not self._census_expanded
        if self._body is not None:
            self._body.update(self._render_body())

    def _render_body(self) -> Group:
        inv = getattr(self.app, "_inv", NetworkInventory())
        events = _events_newest_first([
            ev for ev in self._ring
            if _events_filter_match(ev, self._filter)
        ])
        header = Text()
        header.append(t("Events ({n})", n=len(events)), style="bold cyan")
        header.append(t("  filter: {mode}", mode=t(self._filter)), style="dim")

        if not events:
            body_lines: list[Text] = [Text(t("(no events yet)"), style="dim italic")]
        else:
            body_lines = []
            grouped = _group_consecutive_ble_seen(events)
            for item in _fold_at_launch_census(grouped):
                if isinstance(item, _CensusFold):
                    body_lines.append(
                        _format_census_summary(
                            item, expanded=self._census_expanded,
                        )
                    )
                    if self._census_expanded:
                        for ev, count, latest in item.groups:
                            row = _format_ble_device_seen_event(
                                ev, count=count, latest=latest,
                            )
                            indented = Text("    ")
                            indented.append_text(row)
                            body_lines.append(indented)
                    continue
                ev, count, latest = item
                if isinstance(ev, BLEDeviceSeenEvent):
                    line = _format_ble_device_seen_event(
                        ev, count=count, latest=latest,
                    )
                else:
                    line = _event_format_line(ev, inv)
                if line is not None:
                    body_lines.append(line)

        sections: list = [header, Text("")]
        sections.extend(body_lines)
        sections.append(Text(""))
        sections.append(Text(t("Per-AP σ baseline"), style="bold yellow"))
        sections.append(_baseline_table(self._baselines))
        sections.append(Text(""))
        sections.append(Text(t("Last hour σ sparkline"), style="bold yellow"))
        sections.append(_sigma_sparkline(self._sigma_history))
        return Group(*sections)

    def _render_footer(self) -> Text:
        line = Text()
        line.append(
            t("Filter: 1:roam 2:stir 3:lat 4:link 5:ble 6:bj 7:lan 8:insight 0:all · Esc"),
            style="dim italic",
        )
        return line


class BasicsScreen(ModalScreen):
    """Short glossary for users who are not Wi-Fi specialists."""

    BINDINGS = [
        Binding("escape,b,q", "app.pop_screen", t("Close")),
    ]

    DEFAULT_CSS = scrollable_modal_css("BasicsScreen", "basics", width=90)

    def compose(self) -> ComposeResult:
        body, footer = _basics_content()
        yield Vertical(
            VerticalScroll(
                Static(body, id="basics-content"),
                id="basics-scroll",
            ),
            Static(footer, id="basics-footer"),
            id="basics-box",
        )


def _basics_content() -> tuple[Text, Text]:
    """Glossary as ``(scrollable body, pinned footer)`` so the close
    hint stays visible even when the term list overflows the modal.

    Grouped into Wi-Fi, link health, RF environment, and BLE sections.
    Each entry is a one-paragraph explanation aimed at users who can
    use a Wi-Fi network but have never looked under the hood — not
    at protocol engineers.
    """
    body = Text(no_wrap=False)

    def section(title: str) -> None:
        body.append("\n" + title + "\n", style="bold cyan")

    def term(name: str, desc: str) -> None:
        body.append(f"\n{name}\n", style="bold yellow")
        body.append("  " + desc + "\n")

    body.append(t("Glossary"), style="bold cyan")
    body.append(
        t("  ·  every term diting shows in the dashboard\n"),
        style="dim",
    )

    section(t("Wi-Fi"))

    # Term names that are themselves industry acronyms (SSID, BSSID,
    # RSSI) keep their English form in the heading; the explanation
    # paragraph is what changes between languages.
    term(
        "SSID",
        t(
            "The Wi-Fi name people choose from, such as Meituan or Guest. "
            "Many access points can broadcast the same SSID."
        ),
    )
    term(
        "BSSID",
        t(
            "The radio identity behind one SSID on one AP/radio. A single "
            "physical AP may expose many BSSIDs when it broadcasts several "
            "SSIDs on 2.4 GHz and 5 GHz."
        ),
    )
    term(
        t("AP host"),
        t(
            "diting's best guess for the physical access point that owns "
            "a BSSID. Names you set in ./aps.yaml (optional, next to "
            "aps.example.yaml in the repo) are most accurate; ? labels are "
            "auto-inferred from MAC address patterns when no aps.yaml entry "
            "matches."
        ),
    )
    term(
        t("RSSI / Signal"),
        t(
            "Received signal strength. Less negative is stronger: -45 dBm is "
            "excellent, -65 dBm is usable, and around -75 dBm is weak."
        ),
    )
    term(
        t("Noise / SNR"),
        t(
            "Noise is background radio energy. SNR is signal minus noise; "
            "higher is better. Low SNR can cause retries even when the AP is visible."
        ),
    )
    term(
        t("Band"),
        t(
            "The radio range: 2.4 GHz reaches farther but is crowded; 5 GHz is "
            "faster with shorter range; 6 GHz is newer, cleaner, and shorter range."
        ),
    )
    term(
        t("Channel"),
        t(
            "The slice of a band the AP is using. APs on the same or nearby "
            "channels share airtime, so a quieter channel can help."
        ),
    )
    term(
        t("Width"),
        t(
            "How much spectrum the AP uses, such as 20/40/80 MHz. Wider can be "
            "faster but also easier to interfere with, especially on 2.4 GHz."
        ),
    )
    term(
        t("Security"),
        t(
            "OPEN means no Wi-Fi-layer password/encryption. ENT means enterprise "
            "authentication. WPA2/WPA3 are password or modern secured modes."
        ),
    )
    term(
        t("Roam"),
        t(
            "When the Mac moves from one BSSID to another. Same SSID does not "
            "guarantee the Mac picked the strongest or best AP."
        ),
    )
    term(
        t("Roam score"),
        t(
            "A simple 0-100 guide, not a standard. It rewards strong RSSI, good "
            "SNR, cleaner bands, and quieter channels, and penalizes weak signal, "
            "busy channels, open networks, and security mismatches. A better "
            "candidate is shown only when the same SSID scores clearly higher."
        ),
    )

    section(t("Link health"))
    term(
        t("Latency / RTT"),
        t(
            "Round-trip time of a probe packet to the gateway (ICMP ping) and "
            "to a public DNS server (TCP/53 connect). Under 50 ms feels snappy, "
            "100–200 ms is OK for most things, > 300 ms hurts video calls."
        ),
    )
    term(
        t("Loss"),
        t(
            "Percentage of probes that did not come back inside the window. "
            "0 % is the only good number; even 1–2 % loss to the gateway is "
            "abnormal on a healthy LAN. WAN loss is more variable."
        ),
    )
    term(
        t("Jitter"),
        t(
            "Variation in latency between consecutive probes. Calls and games "
            "feel choppy when jitter is high even if average latency is low."
        ),
    )
    term(
        t("WAN reachability"),
        t(
            "diting probes a public DNS server via TCP port 53 (not ICMP) "
            "because many resolvers block ping. A successful TCP handshake "
            "means the WAN path works even when ping is silent."
        ),
    )

    section(t("RF environment"))
    term(
        t("σ (sigma)"),
        t(
            "Standard deviation of RSSI over a short window. A still room has "
            "low σ (signal barely changes); people walking around or doors "
            "opening push σ up. diting uses σ as the substrate for the "
            "Stir / Environment monitor."
        ),
    )
    term(
        t("Stir / 扰动"),
        t(
            "An event fired when current σ exceeds the AP's running baseline "
            "by ≥3× and clears 5 dB on its own. 'High confidence' if two or "
            "more nearby APs see the spike at the same time; 'medium' alone."
        ),
    )
    term(
        t("Co-located vs spatial channel"),
        t(
            "Same-room APs (RSSI ≥ −60) form a redundancy group: a stir on "
            "two of them at once gets upgraded to high confidence. Far APs "
            "(RSSI −60 to −85) each act as an independent spatial 'lane'. "
            "Below −85 dBm an AP is too noisy to draw conclusions from."
        ),
    )
    term(
        t("Stir is correlation, never presence"),
        t(
            "A stir says 'something in the RF environment changed' — it does "
            "NOT say 'a person walked by'. A passing person, a neighbour AP "
            "rebooting, your phone refreshing a background scan, and a "
            "moving curtain all produce the same σ spike. Treat the signal "
            "as a hint to look, not a claim about who or what."
        ),
    )

    section(t("BLE"))
    term(
        t("BSSID rotation / merged N"),
        t(
            "Privacy-preserving devices (most modern phones, AirPods) rotate "
            "their BLE identifier every ~15 min. diting's fuzzy merger "
            "groups rotations of the same vendor + name + signal range as "
            "one row tagged '(merged N)' so the list does not balloon."
        ),
    )
    term(
        t("Connected vs Advertising"),
        t(
            "Connected: peripherals you're actively using (keyboard, AirPods). "
            "These come from the system Bluetooth stack and rarely change. "
            "Advertising: every device broadcasting nearby; updates every 2 s."
        ),
    )
    term(
        t("iBeacon / Eddystone / Tile"),
        t(
            "Standardised public-format BLE broadcasts. iBeacon and Eddystone "
            "are commercial location beacons; Tile is a tracker. diting "
            "labels them by parsing the public protocol fields, not by guess."
        ),
    )
    term(
        t("Find My target / AirTag"),
        t(
            "Apple Find My broadcasts. AirTag-class hardware never carries a "
            "name (privacy by design). AirPods and Apple Watch broadcast the "
            "same Find My beacon when away from their owner but DO carry a "
            "name — diting uses the name as the AirTag-vs-rest tiebreaker."
        ),
    )
    term(
        t("AirDrop / Hotspot / Watch pairing"),
        t(
            "Apple Continuity protocol broadcasts. diting parses the "
            "manufacturer-data type byte to label what intent the device is "
            "broadcasting (AirDrop transfer, Personal Hotspot, Watch unlock "
            "pairing, etc.) — answers 'why is this Apple device chirping?'."
        ),
    )
    term(
        t("(anonymous) vs (unknown)"),
        t(
            "(anonymous) means the broadcast carries zero identifying info — "
            "no manufacturer ID, no service UUIDs, no name. There is nothing "
            "to look up; the device is a privacy beacon by design. (unknown) "
            "means there IS some data but the lookup chain abstained — that "
            "row is actionable: a missing OUI / member UUID / name pattern."
        ),
    )

    section(t("Insights & threats"))
    term(
        t("Familiarity"),
        t(
            "How often diting has seen this device / AP before, keyed on an "
            "authoritative signal (payload / OUI / MAC), never a spoofable "
            "name: first_time, occasional, habitual, returning. Your everyday "
            "environment scores high and is suppressed so only genuine change "
            "surfaces."
        ),
    )
    term(
        t("INSIGHT"),
        t(
            "A synthesized operational finding diting derives from the raw "
            "event stream — an unfamiliar device cluster nearby, repeated "
            "disconnects, packet loss, latency without loss (jitter), or AP "
            "band-steering. Ranked by salience so the ambient norm stays quiet."
        ),
    )
    term(
        t("THREAT"),
        t(
            "A defensive-security finding (shown red): evil-twin (same SSID on "
            "a different-vendor AP), deauth-storm (rapid forced disconnects), "
            "follows-you (an unfamiliar device that stayed with you across "
            "locations), or security-downgrade (a familiar SSID re-joined on a "
            "weaker cipher). A hint to investigate, not a verdict."
        ),
    )

    footer = Text(no_wrap=True, overflow="crop")
    footer.append("─" * 68 + "\n", style="dim")
    footer.append(
        t("↑/↓/PgUp/PgDn to scroll  ·  Esc or b to close"),
        style="dim italic",
    )
    return body, footer


class CompanionScreen(ModalScreen):
    """Pair a phone from inside the TUI: render the diting-mobile pairing
    QR (generating a pairing on first open) + show channel / relay, with
    re-pair / unpair. Companion modules are imported lazily so the crypto
    stack never loads on the TUI hot path."""

    BINDINGS = [
        Binding("escape,k,q", "app.pop_screen", t("Close")),
        Binding("r", "repair", t("Re-pair")),
        Binding("u", "unpair", t("Unpair")),
        Binding("c", "toggle_camera", t("Camera")),
    ]

    DEFAULT_CSS = """
    CompanionScreen {
        align: center middle;
    }
    CompanionScreen > #companion-box {
        width: auto;
        max-width: 90%;
        height: auto;
        max-height: 90%;
        border: heavy $accent;
        padding: 1 2;
        background: $surface;
    }
    CompanionScreen #companion-scroll {
        height: auto;
        max-height: 1fr;
    }
    CompanionScreen #companion-content,
    CompanionScreen #companion-footer {
        height: auto;
    }
    """

    # Connected-phone count poll cadence — one tiny GET while the
    # screen is open; the timer is scoped to the screen lifecycle.
    _PRESENCE_POLL_S = 4.0
    _CONFIRM_WINDOW_S = 5.0

    def __init__(self) -> None:
        super().__init__()
        self._presence: dict[str, Any] | None = None
        self._presence_errored = False
        self._presence_inflight = False
        self._presence_gen = 0
        self._presence_timer = None
        self._camera_busy = False
        self._camera_status = ""  # transient result line after a toggle
        self._error_status = ""   # relay / pairing validation error
        self._pending_confirm: tuple[str, float] | None = None

    def _active_pending_confirm(self) -> str | None:
        if self._pending_confirm is None:
            return None
        action, deadline = self._pending_confirm
        if time.monotonic() > deadline:
            self._pending_confirm = None
            return None
        return action

    def on_key(self, event) -> None:
        """Cancel any armed destructive confirmation when another key is pressed."""
        pending = self._active_pending_confirm()
        if pending is None:
            return
        if (pending == "unpair" and event.key == "u") or (
            pending == "repair" and event.key == "r"
        ):
            return
        self._pending_confirm = None
        if event.key == "escape":
            event.stop()
        self._refresh()

    def compose(self) -> ComposeResult:
        body, footer = self._content()
        yield Vertical(
            VerticalScroll(
                Static(body, id="companion-content"),
                id="companion-scroll",
            ),
            Static(self._presence_text(), id="companion-presence"),
            Static(footer, id="companion-footer"),
            id="companion-box",
        )

    def on_mount(self) -> None:
        # Poll presence while the screen is open; kick one off immediately
        # so the line resolves from "checking…" without a 4 s wait.
        self._presence_timer = self.set_interval(
            self._PRESENCE_POLL_S, self._poll_presence,
        )
        self.call_after_refresh(self._poll_presence)

    def on_unmount(self) -> None:
        if self._presence_timer is not None:
            self._presence_timer.stop()

    def _presence_text(self) -> Text:
        if os.environ.get("DITING_COMPANION") == "0":
            return Text("↔ " + t("companion muted (--no-companion)"), style="dim")
        return _format_presence_line(
            self._presence,
            errored=self._presence_errored,
            now=datetime.now().astimezone(),
        )

    def _render_presence(self) -> None:
        try:
            self.query_one("#companion-presence", Static).update(
                self._presence_text()
            )
        except NoMatches:
            pass

    async def _poll_presence(self) -> None:
        """Fetch the connected count off the event loop and re-render.
        Never raises — a failed poll degrades to the 'can't confirm'
        state rather than disturbing the screen."""
        import os

        from ..companion import state as cstate
        from ..companion.relay_client import RelayClient

        if self._presence_inflight or not self.is_mounted:
            return
        # Honour the companion mute (`--no-companion` / DITING_COMPANION=0):
        # no relay traffic at all, including the presence poll. Leaves the
        # line in its dim "checking…" rest state.
        if os.environ.get("DITING_COMPANION") == "0":
            return
        self._presence_inflight = True
        poll_gen = self._presence_gen
        try:
            st = cstate.load_state()
            if st is None:
                if poll_gen == self._presence_gen:
                    self._presence = None
                    self._presence_errored = False
                    if self.is_mounted:
                        self._render_presence()
                return
            try:
                client = RelayClient(st.relay_url, st.channel, st.relay_token())
                result = await run_daemon(client.fetch_presence)
            except Exception:
                result = None
            if poll_gen != self._presence_gen:
                return
            if result is None:
                self._presence_errored = True
            else:
                self._presence = result
                self._presence_errored = False
            if self.is_mounted:
                self._render_presence()
        finally:
            self._presence_inflight = False

    def _content(self) -> tuple[Text, Text]:
        import os

        from ..companion import DEFAULT_RELAY_URL
        from ..companion import state as cstate
        from ..companion.protocol.errors import ProtocolError

        footer = Text()
        pending = self._active_pending_confirm()
        if pending == "unpair":
            footer.append(
                t("Press u again to confirm unpair · Esc cancels"),
                style="bold yellow",
            )
        elif pending == "repair":
            footer.append(
                t("Press r again to confirm re-pair · Esc cancels"),
                style="bold yellow",
            )
        else:
            footer.append(t("c camera · r re-pair · u unpair · esc close"), style="dim")

        try:
            st = cstate.load_state()
            created = False
            if st is None:
                relay = os.environ.get("DITING_COMPANION_RELAY") or DEFAULT_RELAY_URL
                st = cstate.PairingState.generate(relay)
                created = True
            # Validate URI before persisting so a malformed DITING_COMPANION_RELAY
            # is never saved to disk or allowed to crash compose().
            qr_uri = st.qr_uri()
            if created:
                st.save()
                # Begin forwarding on the running app immediately.
                self.app._reload_companion()  # type: ignore[attr-defined]
        except (ProtocolError, ValueError, KeyError, OSError) as exc:
            body = Text()
            body.append(t("Companion — scan in diting-mobile") + "\n", style="bold cyan")
            body.append(f"\n{exc}\n", style="bold red")
            return body, footer

        body = Text(no_wrap=True)
        body.append(t("Companion — scan in diting-mobile") + "\n", style="bold cyan")
        body.append(
            t("Forward this Mac's events to your phone — read them anywhere.")
            + "\n\n",
            style="dim",
        )
        body.append(cstate.render_qr(qr_uri))

        # Remote-camera opt-in line: state + any transient toggle result.
        body.append("\n\n")
        body.append(
            t("Remote camera: on") if st.camera_enabled
            else t("Remote camera: off"),
            style="dim",
        )
        if self._camera_status:
            body.append("  ·  " + self._camera_status, style="dim italic")
        if self._error_status:
            body.append("\n" + self._error_status, style="bold red")

        return body, footer

    def action_repair(self) -> None:
        if self._active_pending_confirm() != "repair":
            self._pending_confirm = ("repair", time.monotonic() + self._CONFIRM_WINDOW_S)
            self._error_status = ""
            self._refresh()
            return
        self._pending_confirm = None
        from ..companion import DEFAULT_RELAY_URL
        from ..companion import runtime as cruntime
        from ..companion import state as cstate
        from ..companion.protocol.errors import ProtocolError

        relay = os.environ.get("DITING_COMPANION_RELAY") or DEFAULT_RELAY_URL
        try:
            fresh = cstate.PairingState.generate(relay)
            fresh.qr_uri()  # validate relay URL before deleting old channel
        except (ProtocolError, ValueError) as exc:
            self._error_status = str(exc)
            self._refresh()
            return
        self._error_status = ""
        existing = cstate.load_state()
        if existing is not None and os.environ.get("DITING_COMPANION") != "0":
            self.app.run_worker(
                run_daemon(cruntime.delete_remote_channel, existing),
                exclusive=False,
                name="companion-delete-channel",
            )
        fresh.save()
        self.app._reload_companion()  # type: ignore[attr-defined]
        # New channel → invalidate any in-flight presence poll for the old
        # channel, reset to "checking…", and let the next poll resolve it.
        self._presence_gen += 1
        self._presence = None
        self._presence_errored = False
        self._refresh()
        self.call_after_refresh(self._poll_presence)

    def action_unpair(self) -> None:
        if self._active_pending_confirm() != "unpair":
            self._pending_confirm = ("unpair", time.monotonic() + self._CONFIRM_WINDOW_S)
            self._error_status = ""
            self._refresh()
            return
        self._pending_confirm = None
        from ..companion import runtime as cruntime
        from ..companion import state as cstate

        existing = cstate.load_state()
        if existing is not None and os.environ.get("DITING_COMPANION") != "0":
            self.app.run_worker(
                run_daemon(cruntime.delete_remote_channel, existing),
                exclusive=False,
                name="companion-delete-channel",
            )
        cstate.clear_state()
        self.app._reload_companion()  # type: ignore[attr-defined]
        self.app.pop_screen()

    async def action_toggle_camera(self) -> None:
        """Enable / disable the remote camera from inside the TUI. Enabling
        runs the helper grant in the foreground (the macOS prompt shows over
        the terminal), off the event loop; on success the companion driver is
        rebuilt so capture works live without a restart."""
        if os.environ.get("DITING_COMPANION") == "0":
            return
        if self._camera_busy:
            return
        from ..companion import runtime as cruntime
        from ..companion import state as cstate

        st = cstate.load_state()
        if st is None:
            return  # not paired — nothing to toggle
        if st.camera_enabled:
            cruntime.disable_camera()
            self.app._reload_companion()  # type: ignore[attr-defined]
            self._camera_status = t("disabled")
            self._refresh()
            return
        self._camera_busy = True
        self._camera_status = t("requesting access…")
        self._refresh()
        try:
            ok, status, _frame = await run_daemon(cruntime.enable_camera)
        except Exception:
            ok, status = False, "error"
        finally:
            self._camera_busy = False
        if ok:
            self.app._reload_companion()  # type: ignore[attr-defined] — live
            self._camera_status = t("enabled")
        elif status == "unsupported":
            self._camera_status = t("helper out of date — run diting setup")
        elif status == "no_helper":
            self._camera_status = t("helper not found")
        elif status == "denied":
            self._camera_status = t("access denied — grant Camera in System Settings")
        else:
            self._camera_status = t("access {status}", status=t(status))
        if self.is_mounted:
            self._refresh()

    def _refresh(self) -> None:
        if not self.is_mounted:
            return
        body, footer = self._content()
        try:
            self.query_one("#companion-content", Static).update(body)
            self.query_one("#companion-footer", Static).update(footer)
        except NoMatches:
            return
        self._render_presence()


class WeeklyReportScreen(ModalScreen):
    """7-day network stability, fault attribution & newcomer dwell modal (`w`)."""

    BINDINGS = [
        Binding("escape,w,W,q", "app.pop_screen", t("Close")),
    ]

    DEFAULT_CSS = scrollable_modal_css("WeeklyReportScreen", "weekly", width=92)

    def __init__(self, report: dict[str, Any] | None = None) -> None:
        super().__init__()
        self._initial_report = report

    def compose(self) -> ComposeResult:
        if self._initial_report is not None:
            from ..weekly_report import render_weekly_report_text

            body = Text(render_weekly_report_text(self._initial_report), no_wrap=False)
        else:
            body = Text(t("(loading 7-day network report)"), style="dim italic")
        footer = Text(t("w / Esc / q to close"), style="dim")
        yield Vertical(
            VerticalScroll(
                Static(body, id="weekly-content"),
                id="weekly-scroll",
            ),
            Static(footer, id="weekly-footer"),
            id="weekly-box",
        )

    def on_mount(self) -> None:
        if self._initial_report is None:
            self.call_after_refresh(self._load_report_async)

    async def _load_report_async(self) -> None:
        from ..weekly_report import build_weekly_report, render_weekly_report_text

        if not self.is_mounted:
            return
        try:
            report = await run_daemon(build_weekly_report, days=7.0)
            rendered = Text(render_weekly_report_text(report), no_wrap=False)
        except Exception as exc:  # noqa: BLE001
            rendered = Text(f"({exc})", style="dim italic")
        if not self.is_mounted:
            return
        try:
            self.query_one("#weekly-content", Static).update(rendered)
        except NoMatches:
            pass


