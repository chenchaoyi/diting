"""Pure Rich/text formatters and diagnostic line builders for the diting TUI."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from rich.text import Text

from ..ble import (
    BLEDevice,
    is_ephemeral_token_name,
    is_silent_device,
    lookup_name_vendor,
    service_category,
)
from ..i18n import cell_len, fit_cells, get_lang, pad_cells, t
from ..latency import LatencyAggregate
from ..models import Connection, ScanResult
from ..network import NetworkInventory, cluster_label
from .scoring import (
    _APGroup,
    _band_bucket,
    _band_counts,
    _best_roam_candidate,
    _best_same_ssid_candidate,
    _country_codes,
    _current_channel_load,
    _link_score,
    _recommended_channel,
    _score_style,
)

# Per Phase 4 design (D13 in expand-lan-identification): class column
# moves to the leftmost data position, following the Fing UX
# convention that Type is the column users scan first. The chip slot
# (always emitted, padded when no chip applies) gives `[new]` rows
# the same indent as old rows so the columns stay aligned.
_COL_LAN_CHIP = 7   # "[new]  " or 7 spaces; ZH is 5 cells, padded.


_COL_LAN_STAR = 2   # "★ " for self/gateway, "  " otherwise.


_COL_LAN_CLASS = 10


_COL_LAN_VENDOR = 18


_COL_LAN_NAME = 22


_COL_LAN_IP = 15


_COL_LAN_MAC = 18


_COL_LAN_AGE = 9


_NEW_CHIP_WINDOW_S = 24 * 60 * 60  # rows with first_seen < this get [new]


# Hosts whose first_seen falls within this grace of the LAN poller's
# construction-time are treated as "this session's baseline" — the
# poller is lazy-constructed on first `n`-cycle, so without a grace
# every host that was already in the kernel ARP cache would carry
# the `[new]` chip for the next 24 h. 5 minutes covers the initial
# sweep + a couple of probe ticks; truly novel devices that join
# after that still light up the chip.
_NEW_CHIP_GRACE_S = 5 * 60


def _lan_header_line() -> Text:
    """Column-header row for the LAN panel.

    Class column header is positioned to the left of vendor per the
    Fing-inspired layout. The chip + star slots are blank cells in
    the header so the data rows line up underneath.
    """
    line = Text(no_wrap=True, overflow="crop")
    line.append(pad_cells("", _COL_LAN_CHIP))
    line.append(pad_cells("", _COL_LAN_STAR))
    line.append(pad_cells(t("class"), _COL_LAN_CLASS) + "  ", style="bold dim")
    line.append(pad_cells(t("vendor"), _COL_LAN_VENDOR) + "  ", style="bold dim")
    line.append(pad_cells(t("name"), _COL_LAN_NAME) + "  ", style="bold dim")
    line.append(pad_cells(t("IP"), _COL_LAN_IP) + "  ", style="bold dim")
    line.append(pad_cells(t("MAC"), _COL_LAN_MAC) + "  ", style="bold dim")
    line.append(pad_cells(t("last seen"), _COL_LAN_AGE), style="bold dim")
    return line


def _lan_age_text(host, now: datetime) -> str:
    """Relative ``last_seen`` text for one LAN row."""
    ago = (now - host.last_seen).total_seconds()
    if ago < 2:
        return t("now")
    return _format_duration_short(ago) + t(" ago")


def _lan_row_line(
    host,
    now: datetime,
    *,
    chip_anchor: datetime | None = None,
) -> Text:
    """Render one LANHost as a single-line row.

    Layout: ``[new]  ★  class  vendor  name  IP  MAC  last_seen``.
    Each fixed-width slot is padded to its column width so rows
    line up regardless of chip / star presence.

    ``chip_anchor`` is the LAN poller's construction time, used to
    suppress the `[new]` chip on rows that landed in the very first
    sweep (those are session baseline, not "new"). When None (older
    test fixtures) the grace check is skipped — chip fires whenever
    `first_seen < 24 h` ago.
    """
    if host.is_randomised_mac:
        vendor_cell = t("(random MAC)")
        vendor_style = "dim italic"
    elif host.vendor:
        vendor_cell = host.vendor
        vendor_style = "white"
    else:
        vendor_cell = t("(unknown)")
        vendor_style = "dim"

    if host.is_self:
        name_cell = t("this Mac")
        name_style = "bold cyan"
        star = "★ "
    elif host.is_gateway:
        name_cell = t("gateway")
        name_style = "bold cyan"
        star = "★ "
    elif host.bonjour_name:
        name_cell = host.bonjour_name
        name_style = "white"
        star = "  "
    elif getattr(host, "upnp_friendly_name", None):
        name_cell = host.upnp_friendly_name
        name_style = "white"
        star = "  "
    elif getattr(host, "nbns_name", None):
        name_cell = host.nbns_name
        name_style = "white"
        star = "  "
    elif host.hostname:
        name_cell = host.hostname
        name_style = "dim"
        star = "  "
    else:
        name_cell = t("—")
        name_style = "dim"
        star = "  "

    # Chip slot. `[new]` rows highlight in dim cyan so the eye picks
    # them up while scanning the panel. Self / gateway are never
    # "new" — they exist before this session.
    #
    # Grace check: when chip_anchor is supplied (poller construction
    # time), suppress the chip for hosts whose first_seen lands
    # within the grace window of that anchor. Those are devices the
    # initial sweep discovered — session baseline, not "new". Without
    # this gate every host on the LAN would carry `[new]` for the
    # first 24 h after the user enters the LAN view, making the chip
    # universal noise (audit 2026-05-23, iteration 2).
    is_within_window = (
        (now - host.first_seen).total_seconds() < _NEW_CHIP_WINDOW_S
    )
    if chip_anchor is not None:
        seen_after_grace = (
            (host.first_seen - chip_anchor).total_seconds()
            > _NEW_CHIP_GRACE_S
        )
    else:
        seen_after_grace = True
    is_new = (
        not host.is_self
        and not host.is_gateway
        and is_within_window
        and seen_after_grace
    )
    if is_new:
        chip_text = t("[new]")
    else:
        chip_text = ""

    # Class slot. Empty padding when the classifier didn't fire. The
    # class string itself routes through t() so the ZH catalog
    # translates `tv` → `电视` etc.
    klass = getattr(host, "device_class", None)
    class_cell = t(klass) if klass else ""

    line = Text(no_wrap=True, overflow="crop")
    line.append(
        pad_cells(chip_text, _COL_LAN_CHIP),
        style="dim cyan" if is_new else "dim",
    )
    line.append(star, style="yellow")
    line.append(
        pad_cells(class_cell, _COL_LAN_CLASS) + "  ",
        style="cyan" if klass else "dim",
    )
    line.append(
        fit_cells(vendor_cell, _COL_LAN_VENDOR) + "  ",
        style=vendor_style,
    )
    line.append(
        fit_cells(name_cell, _COL_LAN_NAME) + "  ", style=name_style,
    )
    line.append(
        fit_cells(host.ip, _COL_LAN_IP) + "  ", style="dim",
    )
    line.append(
        fit_cells(host.mac, _COL_LAN_MAC) + "  ", style="dim",
    )
    line.append(_lan_age_text(host, now), style="dim")
    return line


def _ble_display_label(
    name: str | None,
    device_type: str | None,
    device_class: str | None,
) -> tuple[str, str]:
    """Resolve the Name-column / event label for a BLE device via the
    shared cascade: helper name → `(rotating ID)` for high-entropy
    names → Continuity `type` → Nearby-Info `device_class` →
    `(unknown)`.

    Returns ``(text, style)``. The terminal fallback is always
    `(unknown)`, matching the BLE list's Name column — the
    `(anonymous)` vs `(unknown)` decision lives in the VENDOR slot
    (see `_ble_event_vendor_label`). Used by BOTH `_ble_row_line` and
    the event formatters so the two surfaces cannot drift.
    """
    if name and _looks_like_rotating_id(name):
        return t("(rotating ID)"), "dim italic"
    if name:
        return name, "white"
    if device_type:
        return t(device_type), "dim"
    if device_class:
        return t(device_class), "dim"
    return t("(unknown)"), "dim italic"


def _group_header(group: _APGroup, inv: NetworkInventory) -> Text:
    """Render a one-line summary above each group in 'ap' mode."""
    rssis = [r.rssi_dbm for r in group.rows if r.rssi_dbm is not None]
    best = max(rssis) if rssis else None
    worst = min(rssis) if rssis else None
    ssids = sorted({r.ssid for r in group.rows if r.ssid})
    n = len(group.rows)
    bssid_word = t("BSSID") if n == 1 else t("BSSIDs")
    rssi_part = (
        f"{best} dBm" if best == worst or best is None or worst is None
        else f"{best}..{worst} dBm"
    )
    ssid_part = (
        t("  ·  {n} SSID", n=len(ssids)) if len(ssids) == 1
        else t("  ·  {n} SSIDs", n=len(ssids)) if ssids
        else ""
    )
    line = Text(no_wrap=True, overflow="crop")
    line.append("  ── ", style="dim")
    name_style = "bold dim" if group.key.startswith("?") else "bold cyan"
    line.append(group.key, style=name_style)
    line.append(t("  ·  {n} {bssid_word}  ·  {rssi_part}",
                  n=n, bssid_word=bssid_word, rssi_part=rssi_part) + ssid_part,
                style="dim")
    if group.is_current:
        line.append(t("  · current"), style="bold cyan")
    return line


def _fmt(value, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value}{suffix}"


def _tx_max_row_value(conn) -> str:
    # Compose the value half of the Connection panel's "Tx / Max"
    # row. Hides the Max number when `transmit_rate > max_link_speed`
    # (a CoreWLAN staleness on macOS 26 where `maximumLinkSpeed()`
    # under-reports while `transmitRate()` returns the current
    # higher PHY rate — surfacing both reads as self-contradictory).
    tx_str = _fmt(conn.tx_rate_mbps, " Mbps")
    if conn.tx_rate_idle:
        tx_str = tx_str + " " + t("(idle)")
    tx = conn.tx_rate_mbps
    max_ = conn.max_link_speed_mbps
    if (
        tx is not None and max_ is not None and tx > max_
    ):
        return tx_str
    return t("{tx}  /  {max}", tx=tx_str, max=_fmt(max_, " Mbps"))


def _environment_lines(
    results: list[ScanResult],
    current: Connection | None,
    *,
    link: tuple[LatencyAggregate | None, LatencyAggregate | None, str | None] | None = None,
    env: tuple[str, float | None, datetime | None] | None = None,
    spike_window_s: float = 5.0,
) -> list[Text]:
    """Compose the Diagnostics panel rows.

    ``link`` carries the latency aggregates (gateway, wan,
    skipped_reason) when the LatencyPoller is wired up; ``env``
    carries the EnvironmentMonitor's (label, σ, last_event_at)
    triple. Both are optional — the panel renders the legacy five
    rows when either is missing, so a TUI booted before the new
    pollers warm up shows the v0.6.0 surface.
    """
    rows: list[Text] = [
        _visible_networks_line(results),
        _environment_warnings_line(results, current),
        _recommendations_line(results),
        _health_line(results, current),
        _score_line(results, current),
    ]
    if link is not None:
        rows.append(_link_diagnostic_line(*link))
    if env is not None:
        rows.append(_environment_diagnostic_line(*env, spike_window_s=spike_window_s))
    return rows


def _link_diagnostic_line(
    gateway: LatencyAggregate | None,
    wan: LatencyAggregate | None,
    wan_skipped_reason: str | None,
) -> Text:
    """One-line latency / loss / jitter summary for the Diagnostics panel.

    Format::

        Link  gw 12 ms · 0% loss · WAN 18 ms · 0% loss · jitter 3 ms
        Link  ⚠ gw 412 ms · 25% loss · WAN unreachable

    The leading ⚠ glyph appears when *either* target is in trouble
    (lossy / very slow). Loss is rendered as an integer percentage
    so the line stays scannable; jitter is the higher of the two
    targets (the user's eye lands on the worse one anyway).
    """
    line = Text()
    line.append(t("Link  "), style="bold dim")
    if gateway is None or gateway.sample_count == 0:
        # No samples yet — first probe in flight.
        line.append(t("(measuring...)"), style="dim italic")
        return line
    bad = (
        (gateway.loss_pct or 0) >= 10
        or (gateway.rtt_ms or 0) >= 200
        or (wan is not None and (wan.loss_pct or 0) >= 10)
    )
    if bad:
        line.append("⚠ ", style="bold red")
    # Use the same word the Connection panel uses for the gateway
    # field ("Router" / "网关") rather than the abbreviated "gw" the
    # spec drafted — the abbreviation is unfamiliar to non-network
    # readers and inconsistent with the rest of the UI.
    line.append(_link_target_text(t("Router"), gateway))
    if wan is not None and wan.sample_count > 0:
        line.append("  ·  ", style="dim")
        line.append(_link_target_text("WAN", wan))
    elif wan is not None and wan.sample_count == 0 and gateway.sample_count > 0:
        # Probe configured but no samples yet (first WAN tick) —
        # render in flight rather than as 'unreachable'.
        line.append("  ·  ", style="dim")
        line.append(t("WAN {ms} ms", ms="…"), style="dim italic")
    else:
        line.append("  ·  ", style="dim")
        if wan_skipped_reason == "dns_eq_gateway":
            line.append(t("WAN n/a (DNS == gateway)"), style="dim italic")
        elif wan_skipped_reason == "no_dns":
            line.append(t("WAN n/a"), style="dim italic")
        else:
            line.append(t("WAN unreachable"), style="yellow")
    # Jitter: use whichever target reported a non-None MAD; pick the
    # larger of the two when both are present.
    jitters = [
        a.jitter_ms for a in (gateway, wan) if a is not None and a.jitter_ms is not None
    ]
    if jitters:
        line.append("  ·  ", style="dim")
        line.append(t("jitter {ms} ms", ms=int(round(max(jitters)))), style="dim")
    return line


def _link_target_text(label: str, agg: LatencyAggregate) -> Text:
    """Render one ``gw 12 ms · 0% loss`` half of the Link line."""
    text = Text()
    rtt = agg.rtt_ms
    loss = agg.loss_pct
    if rtt is None and (loss or 0) >= 50:
        # Heavy loss with no rtt readings — the probe couldn't reach
        # its target. Different wording per label because the probes
        # use different protocols:
        #
        #   - Router probe is ICMP (echo). A non-responding ICMP target
        #     can still route TCP / HTTP fine — many routers drop or
        #     rate-limit pings while passing normal traffic. Call it
        #     out as ICMP-specific so a user whose browsing works
        #     understands what's actually being said.
        #
        #   - WAN probe is TCP/53. A TCP failure here genuinely means
        #     "the host can't open a connection past the router",
        #     which is much closer to "unreachable" in user terms.
        if label == "WAN":
            text.append(t("WAN unreachable"), style="red")
        else:
            text.append(f"{label}", style="dim")
            text.append(" ", style="dim")
            text.append(t("(no ICMP reply)"), style="red")
        return text
    rtt_str = "?" if rtt is None else f"{int(round(rtt))}"
    style = "white"
    if rtt is not None and rtt >= 200:
        style = "red"
    elif rtt is not None and rtt >= 80:
        style = "yellow"
    text.append(f"{label} {rtt_str} ms", style=style)
    if loss is not None:
        text.append("  ·  ", style="dim")
        loss_int = int(round(loss))
        loss_style = "white"
        if loss_int >= 25:
            loss_style = "red"
        elif loss_int >= 5:
            loss_style = "yellow"
        text.append(t("{loss}% loss", loss=loss_int), style=loss_style)
    return text


def _environment_diagnostic_line(
    label: str,
    sigma: float | None,
    last_event_at: datetime | None,
    *,
    spike_window_s: float = 5.0,
) -> Text:
    """One-line σ summary for the Diagnostics panel.

    Format::

        Environment  stable σ 1.2 dB / 60 s
        Environment  ⚠ active σ 7.8 dB / 60 s · last event 12s ago
    """
    line = Text()
    line.append(t("Environment  "), style="bold dim")
    if label == "active":
        line.append("⚠ ", style="bold yellow")
    style = (
        "yellow" if label == "active"
        else "green" if label == "quiet"
        else "white"
    )
    line.append(t(label), style=style)
    if sigma is not None:
        line.append("  ", style="dim")
        line.append(
            t("σ {db} dB / {n}s",
              db=f"{sigma:.1f}", n=int(spike_window_s)),
            style="dim",
        )
    if last_event_at is not None:
        line.append("  ·  ", style="dim")
        elapsed = max(0, int((datetime.now().astimezone() - last_event_at).total_seconds()))
        line.append(t("last event {n}s ago", n=elapsed), style="dim")
    return line


def _ble_diagnostic_lines(
    devices: list[BLEDevice],
    connected: list[BLEDevice] | None = None,
) -> list[Text]:
    """The four-or-five rows above the BLE list.

    A fifth row appears only when the helper has reported at least one
    connected peripheral; otherwise the panel keeps the v0.5.0 layout
    so users with nothing paired (e.g. a fresh Mac on a clean account)
    do not see a row that is always 0.
    """
    rows = [
        _ble_visible_line(devices),
        _ble_vendors_line(devices),
        _ble_categories_line(devices),
        _ble_closest_line(devices),
    ]
    if connected:
        rows.append(_ble_connected_line(connected))
    return rows


def _ble_visible_line(devices: list[BLEDevice]) -> Text:
    n = len(devices)
    connectable = sum(1 for d in devices if d.is_connectable)
    # An "anonymous" beacon is one with neither vendor nor name — i.e.
    # we cannot say anything about it. Privacy-rotating phones, generic
    # iBeacons, and unknown gadgets all surface this way; tracking the
    # count gives the user a sense of how "private" the local airspace
    # is at a glance.
    # "anonymous" here means a broadcast that carries no identifying
    # info at all (matches the per-row "(anonymous)" placeholder).
    # A device with an unknown vendor_id but otherwise some signal does
    # NOT count — that's "(unknown)", a different problem class.
    anonymous = sum(1 for d in devices if is_silent_device(d))
    line = Text()
    line.append(t("Visible BLE  "), style="bold dim")
    # "advertising", not "total": the list footer counts advertising rows +
    # the separate Connected-peripherals group, so a bare "N total" here read
    # as the grand total and didn't reconcile with the footer (30 vs 32). The
    # Connected count lives on its own diagnostics row.
    line.append(t("{n} advertising", n=n), style="white")
    line.append(t("  ·  {n} connectable", n=connectable), style="dim")
    if anonymous:
        line.append(t("  ·  {n} anonymous", n=anonymous), style="yellow")
    return line


def _ble_vendors_line(devices: list[BLEDevice]) -> Text:
    from collections import Counter
    counts: Counter[str] = Counter()
    unknown = 0
    for d in devices:
        if d.vendor:
            counts[_short_vendor(d.vendor)] += 1
        else:
            unknown += 1
    line = Text()
    line.append(t("Vendors  "), style="bold dim")
    top = counts.most_common(4)
    if not top and unknown == 0:
        line.append(t("(none)"), style="dim")
        return line
    # Counts are already bucketed by `_short_vendor`, so dual spellings
    # ("Apple Inc." vs "Apple, Inc.", "HUAWEI" vs "Huawei") merge cleanly.
    parts: list[str] = [f"{vendor} {n}" for vendor, n in top]
    if unknown:
        # Match the column placeholder convention. The literal `?`
        # prefix scans as a typo in this diagnostics row; `(unknown)`
        # reads naturally and matches the BLE table's empty-vendor
        # cell.
        parts.append(f"{t('(unknown)')} {unknown}")
    line.append("  ·  ".join(parts), style="white")
    # Annotate how many raw advertisement identifiers got folded into
    # the visible rows by merge_for_display. Without this the user
    # reads "Anhui Huami 20" as 20 separate physical devices when
    # really N of them were RPA-rotation duplicates the merger
    # collapsed; the suffix says "the 20 you see is post-merge, with
    # F rotations folded out".
    folded = sum(max(0, d.merged_count - 1) for d in devices)
    if folded:
        line.append("  ·  ", style="white")
        # Name the unit: this counts rotating-ID ADVERTS the merger collapsed,
        # not vendors. Sitting on the Vendors line, a bare "(+183 folded)" read
        # as "+183 more vendors" (impossible with ~30 devices).
        line.append(t("(+{n} rotations folded)", n=folded), style="dim")
    return line


def _ble_categories_line(devices: list[BLEDevice]) -> Text:
    from collections import Counter
    counts: Counter[str] = Counter()
    no_category = 0
    for d in devices:
        # When a high-level class or type is known, count the device ONCE under
        # its single primary bucket so e.g. `type="Amazfit / Zepp"` +
        # `device_class="Wearable"` never double-counts. Only fall back to
        # service-UUID categories when both `device_class` and `type` are absent.
        primary_cat: str | None = d.device_class or d.type
        if primary_cat:
            counts[primary_cat] += 1
            continue
        cats: set[str] = set()
        for s in d.services:
            cat = service_category(s, category_only=True)
            if cat:
                cats.add(cat)
        if cats:
            for c in cats:
                counts[c] += 1
        else:
            no_category += 1
    line = Text()
    line.append(t("Categories  "), style="bold dim")
    common = counts.most_common(5)
    parts: list[str] = [f"{n} {t(c)}" for c, n in common]
    if no_category:
        parts.append(t("{n} other", n=no_category))
    line.append("  ·  ".join(parts) if parts else t("(none)"), style="white")
    return line


def _ble_connected_line(connected: list[BLEDevice]) -> Text:
    """One-line summary of currently-connected peripherals.

    Counts connected devices by service category so the user sees the
    shape of their active Bluetooth links at a glance: "3 peripherals
    · 2 Audio · 1 HID" reads as "AirPods + Magic Keyboard". The line
    is only added to the diagnostics block when at least one peripheral
    is connected — see `_ble_diagnostic_lines`.
    """
    from collections import Counter

    cats: Counter[str] = Counter()
    for d in connected:
        seen: set[str] = set()
        for s in d.services:
            cat = service_category(s)
            if cat and cat != s.upper().replace("-", ""):
                seen.add(cat)
        for c in seen:
            cats[c] += 1
    line = Text()
    line.append(t("Connected  "), style="bold dim")
    parts: list[str] = [t("{n} peripherals", n=len(connected))]
    parts.extend(f"{t(c)} {n}" for c, n in cats.most_common(4))
    line.append("  ·  ".join(parts), style="white")
    return line


def _ble_closest_line(devices: list[BLEDevice]) -> Text:
    line = Text()
    line.append(t("Closest  "), style="bold dim")
    if not devices:
        line.append(t("(none)"), style="dim")
        return line
    # Strongest smoothed RSSI = nearest, matching the BLE list's sort key so
    # Diagnostics `Closest` always agrees with Row #1.
    closest = max(
        devices,
        key=lambda d: (
            d.rssi_smooth if d.rssi_smooth is not None
            else (d.rssi_dbm if d.rssi_dbm is not None else -200)
        ),
    )
    rssi = closest.rssi_smooth if closest.rssi_smooth is not None else closest.rssi_dbm
    vendor_disp = _short_vendor(closest.vendor) if closest.vendor else None
    primary = (
        closest.name
        if (closest.name and not _looks_like_rotating_id(closest.name))
        else (t(closest.type) if closest.type else (t(closest.device_class) if closest.device_class else None))
    )
    if primary and vendor_disp:
        label = f"{primary} ({vendor_disp})"
    elif primary or vendor_disp:
        label = primary or vendor_disp
    elif is_silent_device(closest):
        label = t("(anonymous)")
    else:
        label = t("(unknown)")
    line.append(
        f"{rssi if rssi is not None else '?'} dBm",
        style=_rssi_color(rssi) if rssi is not None else "dim",
    )
    line.append("  ·  ", style="dim")
    line.append(label, style="cyan")
    return line


def _visible_networks_line(results: list[ScanResult]) -> Text:
    counts = _band_counts(results)
    hidden = sum(1 for r in results if not r.ssid and not (r.ssid is None and r.bssid is None))
    redacted = sum(1 for r in results if r.ssid is None and r.bssid is None)
    countries = _country_codes(results)

    line = Text()
    line.append(t("Visible BSSIDs  "), style="bold dim")
    line.append(
        t(
            "{n} total  2.4 GHz: {n2}  5 GHz: {n5}  6 GHz: {n6}",
            n=len(results), n2=counts["2.4G"], n5=counts["5G"], n6=counts["6G"],
        ),
        style="white",
    )
    if hidden:
        line.append(t("  hidden in this scan: {n}", n=hidden), style="dim")
    if redacted:
        line.append(t("  redacted: {n}", n=redacted), style="dim italic")
    if countries:
        style = "yellow" if len(countries) > 1 else "dim"
        line.append(t("  country codes: {codes}", codes="/".join(countries)),
                    style=style)
    return line


def _en_bssid_word(n: int) -> str:
    return "BSSID" if n == 1 else "BSSIDs"


def _environment_warnings_line(
    results: list[ScanResult], current: Connection | None
) -> Text:
    open_count = sum(1 for r in results if r.security == "Open")
    ht40_2g = sum(
        1 for r in results
        if _band_bucket(r) == "2.4G" and (r.channel_width_mhz or 0) >= 40
    )
    current_load = _current_channel_load(results, current)
    warnings: list[tuple[str, str]] = []
    if open_count:
        warnings.append((t("{n} open/no-password {b}",
                          n=open_count, b=_en_bssid_word(open_count)), "yellow"))
    if ht40_2g:
        warnings.append((t("{n} wide 2.4 GHz {b}",
                          n=ht40_2g, b=_en_bssid_word(ht40_2g)), "yellow"))
    if current_load is not None:
        style = "yellow" if current_load >= 5 else "dim"
        warnings.append(
            (t("{n} other {b} on your channel",
               n=current_load, b=_en_bssid_word(current_load)), style)
        )
    if len(_country_codes(results)) > 1:
        warnings.append((t("mixed country codes nearby"), "yellow"))

    line = Text()
    line.append(t("Things to notice  "), style="bold dim")
    if not warnings:
        line.append(t("No obvious environment warnings from the scan."),
                    style="green")
        return line
    for i, (msg, style) in enumerate(warnings):
        if i:
            line.append("  ·  ", style="dim")
        line.append(msg, style=style)
    return line


def _recommendations_line(results: list[ScanResult]) -> Text:
    rec_2g = _recommended_channel(results, "2.4G")
    rec_5g = _recommended_channel(results, "5G")
    line = Text()
    line.append(t("Least crowded channels  "), style="bold dim")
    line.append(t("Estimated from the scan."), style="dim")
    if rec_2g is not None:
        line.append(_channel_hint("2.4 GHz", rec_2g, results, band="2.4G"))
    if rec_5g is not None:
        line.append(_channel_hint("5 GHz", rec_5g, results, band="5G"))
    return line


def _channel_hint(
    label: str,
    channel: int,
    results: list[ScanResult],
    *,
    band: str | None = None,
) -> Text:
    text = Text()
    text.append(t("  {band}: ch{n}", band=label, n=channel), style="cyan")
    if band is None:
        band = (
            "2.4G" if "2.4" in label
            else "6G" if "6" in label
            else "5G" if "5" in label
            else None
        )
    if band is not None:
        heard = any(
            r.channel == channel and _band_bucket(r) == band
            for r in results
        )
    else:
        heard = any(r.channel == channel for r in results)
    if not heard:
        text.append(t(" (no AP heard)"), style="dim")
    return text


def _format_reason_clause(translated: list[str]) -> str:
    """Wrap roam-score reasons in locale-correct list punctuation.

    English: ` (a, b)` — half-width parens, comma separator. Chinese:
    `（a、b）` — full-width parens and a `、` separator, so the clause
    reads as Chinese prose rather than mixing half-width `( )` / `,`
    into Chinese text. The reasons themselves are already translated
    by the caller; this only governs the wrapping punctuation.
    """
    if get_lang() == "zh":
        return "（" + "、".join(translated) + "）"
    return " (" + ", ".join(translated) + ")"


def _health_line(results: list[ScanResult], current: Connection | None) -> Text:
    """Explain the current association in terms a human can act on.

    Vocabulary (``weak`` / ``fair`` / ...) MUST stay in sync with
    ``_link_score`` — the two functions render adjacent rows of the
    Diagnostics panel and a divergence reads as a tool bug. The
    invariant is pinned in ``openspec/specs/roam-detection/spec.md``.
    """
    line = Text()
    line.append(t("Current link  "), style="bold dim")
    if current is None:
        line.append(t("(not associated)"), style="dim italic")
        return line

    issues: list[tuple[str, str]] = []
    if current.rssi_dbm is not None:
        if current.rssi_dbm < -75:
            issues.append((t("weak signal {dbm} dBm", dbm=current.rssi_dbm), "red"))
        elif current.rssi_dbm < -67:
            issues.append((t("usable signal {dbm} dBm", dbm=current.rssi_dbm), "yellow"))
    if current.rssi_dbm is not None and current.noise_dbm is not None:
        snr = current.rssi_dbm - current.noise_dbm
        if snr < 25:
            issues.append((t("SNR {db} dB", db=snr), "yellow"))

    better = _best_same_ssid_candidate(results, current)
    if better is not None:
        candidate, delta = better
        label = _fmt(candidate.bssid)
        if candidate.channel is not None:
            label += f" ch{candidate.channel}"
        issues.append((
            t("stronger same-name AP nearby: +{delta} dB ({label})",
              delta=delta, label=label),
            "bold cyan",
        ))

    if not issues:
        line.append(t("Looks OK"), style="green")
        return line
    for i, (msg, style) in enumerate(issues):
        if i:
            line.append("  ")
        line.append(msg, style=style)
    if better is not None:
        line.append(t("  press c to re-roam"), style="dim")
    return line


def _score_line(results: list[ScanResult], current: Connection | None) -> Text:
    line = Text()
    line.append(t("Roam score  "), style="bold dim")
    if current is None:
        line.append(t("(not associated)"), style="dim italic")
        return line
    current_score = _link_score(current, results, baseline=current)
    candidate = _best_roam_candidate(results, current)
    line.append(t("current {n}/100", n=current_score.score),
                style=_score_style(current_score.score))
    if current_score.reasons:
        # Each reason is its own catalog key so the Chinese version is
        # natural ("信号强") rather than a literal translation of every
        # space-separated word.
        translated = [t(r) for r in current_score.reasons[:2]]
        line.append(_format_reason_clause(translated), style="dim")
    if candidate is None:
        line.append(t("  ·  no clearly better same-SSID BSSID"), style="dim")
        return line
    row, score = candidate
    delta = score.score - current_score.score
    line.append(
        t("  ·  better candidate {n}/100", n=score.score),
        style=_score_style(score.score),
    )
    line.append(f" (+{delta})", style="cyan")
    if row.channel is not None:
        line.append(f" ch{row.channel}", style="dim")
    if row.bssid:
        line.append(f" {row.bssid}", style="dim")
    if score.reasons:
        translated = [t(r) for r in score.reasons[:2]]
        line.append(_format_reason_clause(translated), style="dim")
    line.append(t("  press c to re-roam"), style="dim")
    return line


def _signal_bar(rssi: int | None, length: int = 12) -> Text:
    if rssi is None:
        return Text("░" * length, style="dim")
    # Map -100..-30 dBm to 0..100% (clamp).
    pct = max(0, min(100, (rssi + 100) * 100 // 70))
    filled = pct * length // 100
    bar = Text()
    bar.append("█" * filled, style=_rssi_color(rssi))
    bar.append("░" * (length - filled), style="dim")
    return bar


def _rssi_text(rssi: int | None) -> Text:
    if rssi is None:
        return Text("n/a       ", style="dim")
    return Text(f"{rssi:>4} dBm  ", style=_rssi_color(rssi))


def _rssi_color(rssi: int) -> str:
    if rssi >= -55:
        return "bold green"
    if rssi >= -75:
        return "yellow"
    return "red"


_COL_RSSI = 4


_COL_SIGNAL = 8


_COL_CH = 8


_COL_BAND = 4


_COL_AP = 18


_COL_SSID = 22


_COL_SEC = 7


_COL_BSSID = 17


_COL_WIDTH = 6


def _header_line() -> Text:
    # All left-aligned columns route through pad_cells so CJK headers
    # (e.g. "信号", "频段") consume their two cells per glyph instead of
    # str.ljust's one-byte-per-char accounting. The RSSI column is the
    # only right-aligned one and keeps str.format alignment because its
    # header "RSSI" is ASCII in both languages.
    h = Text(style="bold dim", no_wrap=True, overflow="crop")
    h.append(
        f" {'★':<2}{t('RSSI'):>{_COL_RSSI}}  "
        f"{pad_cells(t('signal'), _COL_SIGNAL)}  "
        f"{pad_cells(t('channel'), _COL_CH)}  "
        f"{pad_cells(t('band'), _COL_BAND)}  "
        f"{pad_cells(t('AP host'), _COL_AP)}  "
        f"{pad_cells(t('SSID'), _COL_SSID)}  "
        f"{pad_cells(t('security'), _COL_SEC)}  "
        f"{pad_cells(t('BSSID'), _COL_BSSID)}  "
        f"{pad_cells(t('width'), _COL_WIDTH)}"
    )
    return h


def _scan_line(r: ScanResult, current_bssid: str | None, inv: NetworkInventory) -> Text:
    is_current = (
        r.bssid is not None
        and current_bssid is not None
        and r.bssid.lower() == current_bssid.lower()
    )
    star = "★" if is_current else " "
    rssi_color = _rssi_color(r.rssi_dbm) if r.rssi_dbm is not None else "dim"

    # When CoreWLAN is fully TCC-redacted (no helper, no Location grant),
    # ssid AND bssid both come back None. Render that state distinctly so
    # it does not look like an AP with an empty SSID.
    redacted = r.bssid is None and r.ssid is None
    if redacted:
        ap_text, ap_style = t("(redacted)"), "dim italic"
        ssid_text, ssid_style = t("(redacted)"), "dim italic"
        bssid_text, bssid_style = t("(redacted)"), "dim italic"
        security_text, security_style = "?", "dim"
    else:
        ap_name = inv.resolve(r.bssid)
        if ap_name is not None:
            ap_text, ap_style = ap_name, "cyan"
        else:
            # Auto-discovery: cluster_label gives the same string for every
            # radio / VAP of the same physical AP, even when the user has
            # not added it to inventory. Lets a brand-new install make
            # sense of the scan without any config.
            ap_text, ap_style = cluster_label(r.bssid), "dim"
        # An empty SSID in a beacon is the 802.11 'hidden' bit — the AP
        # is broadcasting normally, just with the SSID IE blanked. Use
        # "(hidden)" rather than "(no SSID)" since the SSID does exist,
        # it just is not in the air.
        ssid_text = r.ssid or t("(hidden)")
        ssid_style = "white" if r.ssid else "dim italic"
        bssid_text = r.bssid or "???"
        bssid_style = "dim"
        security_text, security_style = _security_badge(r.security)

    # band display uses the short form (2.4G / 5G / 6G) preferring explicit
    # channel_band metadata over channel-number heuristics — fixed width 4
    # keeps subsequent columns aligned.
    band_short = _band_bucket(r) or "?"

    line = Text(no_wrap=True, overflow="crop")
    line.append(f" {star:<2}", style="bold cyan" if is_current else "")
    line.append(f"{r.rssi_dbm if r.rssi_dbm is not None else '?':>{_COL_RSSI}}  ", style=rssi_color)
    line.append(_signal_bar(r.rssi_dbm, length=_COL_SIGNAL))
    line.append("  ")
    # ASCII-only fields keep str.format alignment for speed; ap_text,
    # ssid_text, and bssid_text (which may render localized "(redacted)" in
    # ZH) can hold CJK so they go through fit_cells which counts terminal
    # cells and never chops a wide glyph.
    line.append(f"{r.channel if r.channel is not None else '?':<{_COL_CH}}  ", style="white")
    line.append(f"{band_short:<{_COL_BAND}}  ", style="white")
    line.append(fit_cells(ap_text, _COL_AP) + "  ", style=ap_style)
    line.append(fit_cells(ssid_text, _COL_SSID) + "  ", style=ssid_style)
    line.append(f"{security_text:<{_COL_SEC}}  ", style=security_style)
    line.append(fit_cells(bssid_text, _COL_BSSID) + "  ", style=bssid_style)
    width_str = f"{r.channel_width_mhz}MHz" if r.channel_width_mhz else "?"
    line.append(f"{width_str:<{_COL_WIDTH}}", style="white")
    if is_current:
        line.stylize("on grey15")
    return line


def _security_badge(security: str | None) -> tuple[str, str]:
    if security == "Open":
        return "OPEN", "bold yellow"
    if security is None:
        return "?", "dim"
    if "Enterprise" in security:
        return "ENT", "dim"
    if "WPA3" in security:
        return "WPA3", "dim"
    if "WPA2" in security:
        return "WPA2", "dim"
    if "WPA" in security:
        return "WPA", "dim"
    return security[:_COL_SEC], "dim"


_COL_BLE_RSSI = 4


_COL_BLE_SIGNAL = 8


_COL_BLE_VENDOR = 18


_COL_BLE_NAME = 22


_COL_BLE_SERVICES = 16


_COL_BLE_AGO = 8


_COL_BLE_ID = 10


# A handful of SIG-published vendor names exceed _COL_BLE_VENDOR (18
# cells). Without a shorter form, the column truncates mid-word —
# "Hewlett Packard Enterprise" → "Hewlett Packard En",
# "TomTom International BV" → "TomTom Internation". This map gives the
# common consumer brands a tighter display string. Vendors not listed
# here fall through to ``_fit_vendor`` which adds a trailing "…" so
# truncation is at least signalled.
_BLE_VENDOR_DISPLAY: dict[str, str] = {
    # Unify Bluetooth SIG member-UUID spelling ("Apple Inc.") with the CID
    # 0x004C spelling ("Apple, Inc.") so Apple never splits into two buckets.
    "Apple Inc.": "Apple, Inc.",
    "Hewlett Packard Enterprise": "HP Enterprise",
    "Samsung Electronics Co. Ltd.": "Samsung",
    "Samsung Electronics Co., Ltd.": "Samsung",
    "TomTom International BV": "TomTom",
    "Belkin International, Inc.": "Belkin",
    "Garmin International, Inc.": "Garmin",
    "Logitech International SA": "Logitech",
    "Polar Electro Europe B.V.": "Polar Electro",
    "Anker Innovations Limited": "Anker",
    "HUAWEI Technologies Co., Ltd.": "HUAWEI",
    # Same registrant, mixed-case spelling — both arrive on the wire
    # depending on which OUI block / SIG record the device's
    # advertisement maps to. Aliasing both forms keeps the
    # diagnostics summary consistent regardless.
    "Huawei Technologies Co., Ltd.": "HUAWEI",
    "Murata Manufacturing Co., Ltd.": "Murata",
    "SENNHEISER electronic GmbH & Co. KG": "Sennheiser",
    "Sony Ericsson Mobile Communications": "Sony Ericsson",
    "Honor Device Co., Ltd.": "Honor",
    "Telink Semiconductor Co. Ltd": "Telink Semi",
    "Sony Honda Mobility Inc.": "Sony Honda",
    "Starkey Hearing Technologies": "Starkey Hearing",
    "Anhui Huami Information Technology Co., Ltd.": "Huami",
    # The IEEE registrant for Tuya contains a literal double-space
    # ("Information  Technology"); the dict key has to match
    # verbatim or the alias won't fire. /tui-audit captures from
    # 2026-05-16 confirmed the registrant string came through with
    # the double-space.
    "Hangzhou Tuya Information  Technology Co., Ltd": "Tuya",
    # Long-tail registrants confirmed in a 2026-06-08 live audit —
    # without aliases these render as 40–52-char strings in the events
    # strip (the cap would otherwise truncate them mid-word).
    "Qualcomm Technologies International, Ltd. (QTIL)": "Qualcomm",
    "GuangDong Oppo Mobile Telecommunications Corp., Ltd.": "OPPO",
    "GuangDong Oppo Mobile Telecommunications Corp.,Ltd": "OPPO",
    "vivo Mobile Communication Co., Ltd.": "vivo",
    "vivo Mobile Communication Co.,Ltd": "vivo",
    "Bose Corporation": "Bose",
    "Sonova Consumer Hearing GmbH": "Sennheiser",
    "RESIDEO TECHNOLOGIES, INC.": "Resideo",
    "Sony Corporation": "Sony",
    # Long-tail registrant confirmed in a 2026-06-23 live audit — 29 chars,
    # overflows the event vendor slot without an alias.
    "Edifier International Limited": "Edifier",
    # Common Bluetooth SIG registrants (>24 chars) confirmed in live audits.
    "Bluetrum Technology Co.,Ltd": "Bluetrum",
    "Zhuhai Jieli technology Co.,Ltd": "Jieli",
    "Realtek Semiconductor Corporation": "Realtek",
    "Espressif Systems (Shanghai) Co., Ltd.": "Espressif",
    "Harman International Industries, Inc.": "Harman",
    "OnePlus Electronics (Shenzhen) Co., Ltd.": "OnePlus",
    "Shenzhen Baseus Technology Co., Ltd.": "Baseus",
    "Lenovo (Singapore) Pte Ltd.": "Lenovo",
    "NOTHING TECHNOLOGY LIMITED": "Nothing",
    "Meizu Technology Co., Ltd.": "Meizu",
    "Dell Computer Corporation": "Dell",
    "Google LLC": "Google",
}


def _norm_vendor_key(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[,.]+", " ", name.strip())).strip().lower()


_BLE_VENDOR_DISPLAY_NORM: dict[str, str] = {
    _norm_vendor_key(k): v
    for k, v in _BLE_VENDOR_DISPLAY.items()
}


def _short_vendor(name: str) -> str:
    """Return the compact display alias for a BLE vendor string, tolerating
    SIG/OUI differences in casing, punctuation, double-spaces, and trailing periods."""
    norm = _norm_vendor_key(name)
    return _BLE_VENDOR_DISPLAY_NORM.get(norm, _BLE_VENDOR_DISPLAY.get(name, name))


def _fit_vendor(name: str) -> str:
    """Fit a vendor name into ``_COL_BLE_VENDOR`` cells.

    Applies the alias map first; if the result still overflows, append
    "…" (one cell) so the truncation is visible rather than blending
    into the next column.
    """
    display = _short_vendor(name)
    return fit_cells(display, _COL_BLE_VENDOR, ellipsis=True)


# High-entropy local-name shapes that BLE devices publish in lieu of
# a real device name: Apple Continuity Find-My / Handoff rotating IDs
# (`NZ1NhvIw3H5T5cSy3kULrJ`) and pure 16+ hex tokens. Deliberately
# excludes real vendor-prefixed hardware names like `BOE_d49e3b416bd9`
# or `HUAWEI_Watch_GT4`.
_ROTATING_ID_RE = re.compile(r"^[A-Za-z0-9+/=_\-]{16,}$")


_VENDOR_SERIAL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,15}_[0-9a-fA-F]{4,16}$")


_REAL_NAME_PREFIXES: tuple[str, ...] = (
    "iphone", "ipad", "mac", "airpods", "homepod",
    "apple tv", "apple watch", "beats",
)


def _looks_like_rotating_id(name: str | None) -> bool:
    """Return True when ``name`` reads like a rotating-identifier
    string rather than a human-readable device name.

    Used by the BLE row renderer to substitute the locale-stable
    `(rotating ID)` placeholder so the panel doesn't read opaque
    base64-shaped strings as if they were device names. The raw
    value is preserved on `BLEDevice.name` and surfaced by the BLE
    detail modal under a `Raw name:` row.
    """
    if not name:
        return False
    if any(ch.isspace() for ch in name):
        return False
    lo = name.lower()
    if any(lo.startswith(pfx) for pfx in _REAL_NAME_PREFIXES):
        return False
    if _VENDOR_SERIAL_NAME_RE.match(name) or len(name.split("_")) >= 3:
        return False
    if lookup_name_vendor(name) is not None:
        return False
    return bool(_ROTATING_ID_RE.match(name)) or is_ephemeral_token_name(name)


def _ble_header_line() -> Text:
    h = Text(style="bold dim", no_wrap=True, overflow="crop")
    h.append(
        f" {'★':<2}{t('RSSI'):>{_COL_BLE_RSSI}}  "
        f"{pad_cells(t('signal'), _COL_BLE_SIGNAL)}  "
        f"{pad_cells(t('vendor'), _COL_BLE_VENDOR)}  "
        f"{pad_cells(t('name'), _COL_BLE_NAME)}  "
        f"{pad_cells(t('services'), _COL_BLE_SERVICES)}  "
        f"{pad_cells(t('last seen'), _COL_BLE_AGO)}  "
        f"{pad_cells(t('id'), _COL_BLE_ID)}"
    )
    return h


def _ble_row_line(d: BLEDevice, now: datetime) -> Text:
    # Display the same smoothed RSSI that `merge_for_display` sorts by so the
    # `★RSSI` column is monotonically ordered (the detail modal still shows
    # both raw live and smoothed values).
    display_rssi = d.rssi_smooth if d.rssi_smooth is not None else d.rssi_dbm
    rssi_color = _rssi_color(display_rssi) if display_rssi is not None else "dim"
    rssi_text = (
        f"{display_rssi:>{_COL_BLE_RSSI}}"
        if display_rssi is not None
        else f"{'?':>{_COL_BLE_RSSI}}"
    )
    if d.vendor:
        vendor_cell = _fit_vendor(d.vendor)
    else:
        # Distinguish "(anonymous)" — broadcast carries no identifying
        # info at all — from "(unknown)" — broadcast had data but the
        # vendor lookup chain abstained. The user can act on the second
        # (file an OUI / cid gap); the first is a physical-data limit.
        placeholder = "(anonymous)" if is_silent_device(d) else "(unknown)"
        vendor_cell = pad_cells(t(placeholder), _COL_BLE_VENDOR)
    # Name column cascade: helper-provided name → schema-3 `type`
    # (Find My target / MS device beacon / Apple Proximity / iBeacon /
    # AirTag …) → Apple Nearby Info `device_class` (iPhone / Mac /
    # Apple Watch) → (unknown). The cascade promotes data that USED
    # to live only in the Services column, so a row whose helper
    # tagged it `Find My target` no longer reads as "(unknown) /
    # Find My target · Find My" — it reads "Find My target /
    # Find My", with the Name column doing real work.
    # Shared cascade (also drives the event formatters): helper name →
    # (rotating ID) for high-entropy strings → type → device_class →
    # (unknown). BLEDetailScreen still surfaces the raw value under
    # `Raw name:` when the helper handed us a rotating-identifier string.
    name_text, name_style = _ble_display_label(d.name, d.type, d.device_class)
    label_text = _ble_label_summary(d)
    age_text = _ble_age_text(d, now)
    id_short = d.identifier[:8]
    # `_ble_label_summary` is now service-category-only (the type /
    # device_class branch moved to the Name column above), so the
    # column never carries the deep-ID highlight; dim throughout.
    label_style = "dim"

    line = Text(no_wrap=True, overflow="crop")
    # Selection star reserved for future use; no devices are "current"
    # in the BLE view because BLE doesn't expose an association concept.
    line.append(f" {' ':<2}")
    line.append(f"{rssi_text}  ", style=rssi_color)
    line.append(_signal_bar(display_rssi, length=_COL_BLE_SIGNAL))
    line.append("  ")
    line.append(vendor_cell + "  ",
                style="cyan" if d.vendor else "dim")
    line.append(fit_cells(name_text, _COL_BLE_NAME, ellipsis=True) + "  ", style=name_style)
    line.append(fit_cells(label_text, _COL_BLE_SERVICES, ellipsis=True) + "  ",
                style=label_style)
    # Use fit_cells (not raw f-string ljust) because t("now") resolves
    # to "刚刚" in zh — 2 code points but 4 terminal cells. str.ljust
    # would pad to 6 spaces (= 8 code points / 10 cells), shoving the
    # id column 2 cells right of where the header expects.
    line.append(fit_cells(age_text, _COL_BLE_AGO) + "  ", style="dim")
    line.append(f"{id_short:<{_COL_BLE_ID}}", style="dim")
    if d.merged_count > 1:
        line.append("  ")
        line.append(t("(merged {n})", n=d.merged_count), style="cyan")
    return line


def _ble_connected_row_line(d: BLEDevice) -> Text:
    """One row in the Connected section.

    No RSSI / signal column (retrieveConnectedPeripherals returns no
    signal reading and we deliberately do not call readRSSI()), and no
    "last seen" age (connected devices' identity is stable until the
    helper's next snapshot prunes them). The remaining columns mirror
    the advertising row layout so both sections align visually.
    """
    if d.name and _looks_like_rotating_id(d.name):
        name_text = t("(rotating ID)")
        name_style = "dim italic"
    elif d.name:
        name_text = d.name
        name_style = "white"
    else:
        name_text = t("(unknown)")
        name_style = "dim italic"
    label_text = _ble_label_summary(d)
    # Connected IOBluetoothDevice identifiers are BT MACs (`aa-bb-cc-dd-ee-ff`);
    # slicing the first 8 chars shows only the OUI prefix (identical across
    # same-brand peripherals). Show the trailing 8 chars (`dd-ee-ff`) for MACs.
    id_short = (
        d.identifier[-8:]
        if len(d.identifier) == 17 and d.identifier.count("-") == 5
        else d.identifier[:8]
    )
    dash = "—"

    line = Text(no_wrap=True, overflow="crop")
    line.append(f" {' ':<2}")
    line.append(f"{dash:>{_COL_BLE_RSSI}}  ", style="dim")
    line.append(" " * _COL_BLE_SIGNAL)
    line.append("  ")
    # Vendor for connected peripherals is resolved from the BT MAC's
    # OUI prefix (see ble.lookup_oui_vendor); when the prefix is in the
    # bundled subset we render the brand cyan exactly like the
    # advertising rows, when it is not we fall back to "(unknown)" dim.
    # Connected peripherals never have a fully-silent broadcast — at
    # minimum the helper provides a name and HID services — so the
    # "(anonymous)" branch from advertising rows does not fire here.
    if d.vendor:
        vendor_cell = _fit_vendor(d.vendor)
    elif is_silent_device(d):
        vendor_cell = pad_cells(t("(anonymous)"), _COL_BLE_VENDOR)
    else:
        vendor_cell = pad_cells(t("(unknown)"), _COL_BLE_VENDOR)
    vendor_style = "cyan" if d.vendor else "dim"
    line.append(vendor_cell + "  ", style=vendor_style)
    line.append(fit_cells(name_text, _COL_BLE_NAME, ellipsis=True) + "  ", style=name_style)
    label_style = "white" if (d.type or d.device_class) else "dim"
    line.append(fit_cells(label_text, _COL_BLE_SERVICES, ellipsis=True) + "  ",
                style=label_style)
    # Connected peripherals have no advertisement timestamp, but they
    # ARE live by definition — render the AGO column as "online" rather
    # than the same em-dash used for genuinely-missing values.
    line.append(fit_cells(t("online"), _COL_BLE_AGO) + "  ", style="dim")
    line.append(f"{id_short:<{_COL_BLE_ID}}", style="dim")
    return line


def _ble_section_header(label: str, count: int, width: int = 80) -> Text:
    """A section divider row inside the BLE panel body. Mirrors the
    look of a markdown ``──── X ────`` rule so the eye finds the
    boundary even at a glance."""
    title = t(f"{label} ({{n}})", n=count) if False else (
        t(label) + f" ({count})"
    )
    # Build "── {title} ──...──" filling to width.
    prefix = "── "
    suffix_min = 4  # at least " ──" trailing
    used = cell_len(prefix) + cell_len(title) + 1  # +1 trailing space before fill
    fill_len = max(width - used - suffix_min, 4)
    line = Text(style="dim", no_wrap=True, overflow="crop")
    line.append(prefix)
    line.append(title, style="bold dim")
    line.append(" " + "─" * fill_len)
    return line


def _ble_services_summary(
    services: tuple[str, ...],
    *,
    vendor: str | None = None,
) -> str:
    if not services:
        return ""
    vendor_norms: set[str] = set()
    if vendor:
        vendor_norms.add(re.sub(r"\s+", " ", vendor.strip()).lower().rstrip("."))
        vendor_norms.add(
            re.sub(r"\s+", " ", _short_vendor(vendor).strip()).lower().rstrip(".")
        )
    from ..ble import _LONG_MEMBER_UUIDS

    cats: list[str] = []
    seen: set[str] = set()
    for s in services:
        # Skip vendor-identifying 128-bit UUIDs that already populated the
        # Vendor column (e.g. Huami 5A310100-... → "Huami").
        if vendor_norms and len(s) > 8:
            u128_vendor = _LONG_MEMBER_UUIDS.get(s.upper().replace("-", ""))
            if u128_vendor:
                u_norm = re.sub(r"\s+", " ", u128_vendor.strip()).lower().rstrip(".")
                u_short = re.sub(r"\s+", " ", _short_vendor(u128_vendor).strip()).lower().rstrip(".")
                if u_norm in vendor_norms or u_short in vendor_norms:
                    continue
        cat = service_category(s)
        # Skip member-UUID labels that merely echo the Vendor column
        # (e.g. "Bose Corporation", "Sony Corporation", "Qualcomm Techno…").
        if vendor_norms:
            cat_norm = re.sub(r"\s+", " ", cat.strip()).lower().rstrip(".")
            cat_short = re.sub(r"\s+", " ", _short_vendor(cat).strip()).lower().rstrip(".")
            if cat_norm in vendor_norms or cat_short in vendor_norms:
                continue
        # Translate categories that have catalog entries; raw UUIDs
        # pass through unchanged. Compact "Device Information" in EN so it
        # fits cleanly inside the 16-cell Services column without ellipsis.
        translated = t(cat)
        if translated == "Device Information":
            translated = "Device Info"
        if translated in seen:
            continue
        seen.add(translated)
        cats.append(translated)
    return ", ".join(cats[:3])


def _ble_label_summary(d: BLEDevice) -> str:
    """Service-category summary for the row's Services column.

    Returns the translated, deduplicated list of service-UUID
    categories (Audio / HID / Heart Rate / …), capped at three.
    Empty string when the device advertises no recognised services.

    Schema-3 ``type`` (Find My target / MS device beacon / iBeacon /
    AirTag) and Apple Nearby Info ``device_class`` are NOT
    surfaced here — they moved one column to the left into the Name
    column's cascade in :func:`_ble_row_line`. Keeping the Services
    column purely service-UUID-derived eliminates the
    "(unknown) / Find My target · Find My" redundancy where the same
    fact rendered in two columns.
    """
    return _ble_services_summary(d.services, vendor=d.vendor)


def _short_age_seconds(last_seen: datetime, now: datetime) -> str:
    delta = (now - last_seen).total_seconds()
    if delta < 1:
        return t("now")
    return t("{n}s", n=int(delta))


def _ble_age_text(d: BLEDevice, now: datetime) -> str:
    return _short_age_seconds(d.last_seen, now)


_COL_MDNS_VENDOR = 18


_COL_MDNS_NAME = 26


# 16 (not 14) so "Apple Companion" (15 cells — the longest category
# string in src/diting/data/bonjour_services.json) fits without
# being truncated to "Apple Companio". `fit_cells` doesn't add an
# ellipsis indicator, so a too-narrow column produced silently-
# truncated category names.
_COL_MDNS_SERVICES = 16


_COL_MDNS_AGE = 8


# Hostname column was 18, truncating real-world hostnames like
# ``ccy-MBP2024-M4-Office.local.`` mid-word (the trailing ``.local.``
# strip + 18-cell fit produced ``ccy-MBP2024-M4-Off``). Widened to 26
# so typical workstation / device names render in full at terminal
# widths >= 140 cells.
_COL_MDNS_HOST = 26


def _bonjour_header_line() -> Text:
    h = Text(style="bold dim", no_wrap=True, overflow="crop")
    h.append(
        f"  {pad_cells(t('vendor'), _COL_MDNS_VENDOR)}  "
        f"{pad_cells(t('name'), _COL_MDNS_NAME)}  "
        f"{pad_cells(t('services'), _COL_MDNS_SERVICES)}  "
        f"{pad_cells(t('last seen'), _COL_MDNS_AGE)}  "
        f"{pad_cells(t('host'), _COL_MDNS_HOST)}"
    )
    return h


def _strip_service_suffix(name: str, service_type: str) -> str:
    """Strip the redundant ``.<service-type>.local.`` suffix from a
    Bonjour service-instance name.

    RFC 6763 names are of the form ``<friendly>.<service-type>.local.``,
    so the trailing service-type is already shown one column over.
    Stripping it during render recovers ~12 cells per row without
    losing information. Falls through cleanly if the suffix isn't
    present (defensive for non-standard announce shapes).
    """
    if not name or not service_type:
        return name
    # Service types from zeroconf typically end with `.local.`; the
    # name embeds them dot-prefixed. Try both with and without the
    # trailing dot so we tolerate either shape.
    candidates = [
        "." + service_type.rstrip("."),
        "." + service_type.rstrip(".") + ".",
        "." + service_type,
    ]
    for suffix in candidates:
        if suffix and name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    # RAOP (AirPlay audio) instance names use a `<MAC-as-hex>@<friendly>`
    # format that's machine-only clutter. The friendly half matches
    # the AirPlay sibling row's name, so stripping the prefix makes
    # the two rows for the same speaker line up.
    if service_type.startswith("_raop.") and "@" in name:
        mac_part, sep, rest = name.partition("@")
        # Be defensive: only strip when the prefix really looks like
        # a 12-hex-digit MAC. Other `@` uses (e.g. user@host) should
        # pass through unchanged.
        if (
            len(mac_part) == 12
            and all(c in "0123456789abcdefABCDEF" for c in mac_part)
        ):
            name = rest
    return name


def _bonjour_borrow_vendor(d, lan_lookup) -> str | None:
    """Look up the LAN-side OUI vendor for a Bonjour device's IP.

    Used by the Bonjour row + the Bonjour detail modal's
    `LAN cross-reference` section. Returns the LAN host's vendor
    string (already normalized for display) or None when no LAN
    record matches the device's first IPv4 address.

    IPv4-only: Bonjour devices on a LAN typically have an IPv4
    address even when they also publish IPv6. The LAN inventory
    is keyed by IPv4 (the ARP cache is v4 only).
    """
    if lan_lookup is None:
        return None
    addresses = getattr(d, "addresses", None) or ()
    for addr in addresses:
        if ":" in addr:
            continue  # skip IPv6
        host = lan_lookup(addr)
        if host is not None:
            return host.vendor
    return None


def _normalize_bonjour_host(raw_host: str | None) -> str:
    host = (raw_host or "").rstrip(".")
    if host.endswith(".local"):
        host = host[: -len(".local")]
    return host.lower()


def _bonjour_row_line(
    d,
    now: datetime,
    *,
    lan_lookup=None,
    host_vendors: dict[str, str] | None = None,
) -> Text:
    # Vendor cell. Bonjour-derived vendor (name-pattern + service
    # hints in `mdns.resolve_vendor`) is often None for non-Apple
    # gear because mDNS doesn't carry an IEEE OUI. When `lan_lookup`
    # or sibling services on the same host supply a vendor, borrow it
    # and style dim-cyan so SSH/HTTP rows on a Mac don't show `(unknown)`.
    if d.vendor:
        vendor_cell = fit_cells(d.vendor, _COL_MDNS_VENDOR)
        vendor_style = "cyan"
    else:
        borrowed = (
            host_vendors.get(_normalize_bonjour_host(d.host))
            if host_vendors and d.host
            else None
        )
        if not borrowed:
            borrowed = _bonjour_borrow_vendor(d, lan_lookup)
        if borrowed:
            vendor_cell = fit_cells(borrowed, _COL_MDNS_VENDOR)
            vendor_style = "dim cyan"
        else:
            vendor_cell = pad_cells(t("(unknown)"), _COL_MDNS_VENDOR)
            vendor_style = "dim"
    # Strip the redundant ``._airplay._tcp.local.`` suffix from the
    # service-instance name — the service type is already shown in
    # the Services column one cell to the right.
    raw_name = _strip_service_suffix(d.name or "", d.service_type)
    name_text = raw_name if raw_name else t("(unknown)")
    name_style = "white" if raw_name else "dim italic"
    category = t(d.category) if d.category else ""
    age_text = _bonjour_age_text(d, now)
    # Host cell — strip the trailing dot for readability.
    # Strip trailing dot then the universal ``.local`` suffix that
    # every Bonjour host carries — recovers six cells on every row
    # without losing information (mDNS is link-local by definition).
    host = (d.host or "").rstrip(".")
    if host.endswith(".local"):
        host = host[: -len(".local")]
    if not host:
        host = "—"

    line = Text(no_wrap=True, overflow="crop")
    line.append("  ")
    line.append(vendor_cell + "  ", style=vendor_style)
    line.append(fit_cells(name_text, _COL_MDNS_NAME, ellipsis=True) + "  ", style=name_style)
    line.append(fit_cells(category, _COL_MDNS_SERVICES, ellipsis=True) + "  ", style="dim")
    line.append(fit_cells(age_text, _COL_MDNS_AGE) + "  ", style="dim")
    line.append(fit_cells(host, _COL_MDNS_HOST), style="dim")
    return line


def _bonjour_age_text(d, now: datetime) -> str:
    return _short_age_seconds(d.last_seen, now)


def _bonjour_group_hosts(devices: list) -> list[tuple[str, list]]:
    """Group Bonjour devices by case-folded host display key, newest-host-first.

    Shared by `_bonjour_by_host_rows()` and the app's `by-host` selection,
    click, lookup, and stale-selection pruning so rendered row keys and
    interaction keys stay 1:1.
    """
    groups: dict[str, list] = {}
    display_host: dict[str, str] = {}
    for d in devices:
        # Same display normalisation as `_bonjour_row_line` so the
        # group key matches what the user sees in the host column.
        host = (d.host or "").rstrip(".")
        if host.endswith(".local"):
            host = host[: -len(".local")]
        if not host:
            host = (
                ",".join(d.addresses) if getattr(d, "addresses", None)
                else _bonjour_row_key(d)
            )
        norm = host.lower()
        display_host.setdefault(norm, host)
        groups.setdefault(norm, []).append(d)

    host_order = sorted(
        groups.keys(),
        key=lambda h: max(d.last_seen for d in groups[h]),
        reverse=True,
    )
    return [(display_host[h], groups[h]) for h in host_order]


def _bonjour_by_host_rows(
    devices: list, now: datetime, *, lan_lookup=None,
) -> list[tuple[Text, str]]:
    """Render the Bonjour panel grouped by host.

    Each row carries one host. The services column folds every service
    type announced by that host into an alphabetically-ordered,
    comma-joined string (`AirPlay, AirPlay audio, Apple Companion, …`).
    Truncated via ``fit_cells(..., ellipsis=True)`` so long lists collapse
    with an ellipsis instead of overflowing the column.

    The row's vendor / name / age / host fields come from the
    freshest service announce for that host. The row key is the host
    string (with the trailing ``.`` stripped) — distinct from the
    per-service `_bonjour_row_key` used in `service` mode, but stable
    across re-sorts in `by-host` mode.

    Hosts without an announced ``host`` field (rare) fall back to
    joining their addresses or to the per-service key as a last
    resort, so every row still has a unique cursor target.
    """
    out: list[tuple[Text, str]] = []
    for host, members in _bonjour_group_hosts(devices):
        freshest = max(members, key=lambda d: d.last_seen)
        # Vendor / name / age come from the freshest member. When
        # Bonjour-derived vendor is None, fall back to the LAN side's
        # OUI-resolved vendor (matched by IPv4 address). Try each
        # member of the group so a host that publishes some services
        # with addresses and others without still wins the lookup.
        peer_vendor = freshest.vendor or next(
            (m.vendor for m in members if m.vendor), None
        )
        if peer_vendor:
            vendor_cell = fit_cells(peer_vendor, _COL_MDNS_VENDOR)
            vendor_style = "cyan" if freshest.vendor else "dim cyan"
        else:
            lan_vendor = None
            for member in members:
                lan_vendor = _bonjour_borrow_vendor(member, lan_lookup)
                if lan_vendor:
                    break
            if lan_vendor:
                vendor_cell = fit_cells(lan_vendor, _COL_MDNS_VENDOR)
                vendor_style = "dim cyan"
            else:
                vendor_cell = pad_cells(t("(unknown)"), _COL_MDNS_VENDOR)
                vendor_style = "dim"
        raw_name = _strip_service_suffix(
            freshest.name or "", freshest.service_type,
        )
        name_text = raw_name if raw_name else t("(unknown)")
        name_style = "white" if raw_name else "dim italic"

        # Folded services column. Alphabetically by short category
        # name keeps the order stable across rerenders.
        cats = sorted({
            t(d.category) for d in members if d.category
        })
        services_text = ", ".join(cats) if cats else ""
        services_cell = fit_cells(services_text, _COL_MDNS_SERVICES, ellipsis=True)

        age_text = _bonjour_age_text(freshest, now)

        line = Text(no_wrap=True, overflow="crop")
        line.append("  ")
        line.append(vendor_cell + "  ", style=vendor_style)
        line.append(
            fit_cells(name_text, _COL_MDNS_NAME, ellipsis=True) + "  ",
            style=name_style,
        )
        line.append(services_cell + "  ", style="dim")
        line.append(
            fit_cells(age_text, _COL_MDNS_AGE) + "  ", style="dim",
        )
        line.append(fit_cells(host, _COL_MDNS_HOST), style="dim")

        out.append((line, host))
    return out


def _bonjour_diagnostic_lines(devices) -> list[Text]:
    """Three-row mDNS-side diagnostic summary for the Diagnostics
    panel when the active view is `mdns`.
    """
    from collections import Counter
    n = len(devices)
    services: Counter[str] = Counter()
    vendors: Counter[str] = Counter()
    unknown_vendor = 0
    for d in devices:
        if d.category:
            services[d.category] += 1
        if d.vendor:
            vendors[d.vendor] += 1
        else:
            unknown_vendor += 1

    rows: list[Text] = []
    # Row 1: visible total + service-type count.
    line = Text()
    line.append(t("Visible Bonjour  "), style="bold dim")
    line.append(t("{n} total", n=n), style="white")
    if services:
        # The "  ·  " separator is composed locally so the catalog key
        # is just the translated phrase ("{n} service types" / "{n} 种服务"),
        # not the phrase-plus-leading-separator combo. Same pattern the
        # other diagnostic rows use.
        line.append("  ·  ", style="dim")
        line.append(t("{n} service types", n=len(services)), style="dim")
    rows.append(line)

    # Row 2: top services.
    if services:
        top = services.most_common(3)
        parts = [f"{n} {t(cat)}" for cat, n in top]
        line = Text()
        line.append(t("Top services  "), style="bold dim")
        line.append("  ·  ".join(parts), style="white")
        rows.append(line)

    # Row 3: top vendors.
    if vendors or unknown_vendor:
        top = vendors.most_common(3)
        parts = [f"{n} {v}" for v, n in top]
        if unknown_vendor:
            # Match the column placeholder convention used elsewhere
            # (`(unknown)`); a literal `?` reads as a typo in the
            # diagnostics row.
            parts.append(f"{t('(unknown)')} {unknown_vendor}")
        line = Text()
        line.append(t("Top vendors  "), style="bold dim")
        line.append("  ·  ".join(parts), style="white")
        rows.append(line)
    return rows


def _lan_diagnostic_lines(update) -> list[Text]:
    """Three-row LAN-inventory diagnostic summary for the Diagnostics
    panel when the active view is `lan`.

    ``update`` is a ``LANInventoryUpdate`` (never None — the caller
    handles None by showing the sweeping placeholder instead).
    """
    hosts = update.hosts
    n = len(hosts)
    named = sum(1 for h in hosts if h.bonjour_name)
    unknown_vendor = sum(1 for h in hosts if h.vendor is None and not h.is_randomised_mac)
    random_macs = sum(1 for h in hosts if h.is_randomised_mac)

    rows: list[Text] = []

    # Row 1: visible total + named + unknown-vendor counts.
    line = Text()
    line.append(t("LAN inventory  "), style="bold dim")
    line.append(t("{n} host", n=n) if n == 1 else t("{n} hosts", n=n), style="white")
    if named:
        line.append("  ·  ", style="dim")
        line.append(t("{n} named (Bonjour)", n=named), style="dim")
    if unknown_vendor:
        line.append("  ·  ", style="dim")
        line.append(t("{n} unknown vendor", n=unknown_vendor), style="dim")
    if random_macs:
        line.append("  ·  ", style="dim")
        line.append(t("{n} random MAC", n=random_macs), style="dim")
    rows.append(line)

    # Row 2: subnet + cap annotation. The label is the bold-dim
    # prefix; the value is just the CIDR — earlier drafts had
    # "subnet {cidr}" but it doubled "子网 子网" in ZH because both
    # the label and the prefix translate to 子网. The EN side also
    # reads cleaner without the redundant lowercase word.
    line = Text()
    line.append(t("Subnet  "), style="bold dim")
    line.append(update.subnet, style="white")
    if update.subnet_capped:
        # We cap at /cap_prefix; the original netmask was wider. We
        # don't carry the original width on the update (would just
        # be cosmetic), so the annotation just says "capped" without
        # the numeric original.
        line.append(t("  · capped"), style="dim")
    rows.append(line)

    # Row 3: last-sweep relative time. Same shape as Row 2 — the
    # label tells the user this is "Last sweep"; the value is just
    # the relative time. ZH was doubling "上次扫描 上次扫描" for the
    # same root cause as Row 2.
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    ago = (now - update.last_sweep_at).total_seconds()
    line = Text()
    line.append(t("Last sweep  "), style="bold dim")
    line.append(_format_duration_short(ago) + t(" ago"), style="white")
    rows.append(line)
    return rows


def _format_duration_short(seconds: float) -> str:
    """Compact human duration: ``35s``, ``4m 12s``, ``1h 03m``."""
    s = int(seconds)
    if s < 0:
        s = 0
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s % 3600) // 60:02d}m"


def _free_space_distance_m(tx_power_dbm: int, rssi_dbm: int) -> float | None:
    """Rough free-space distance estimate from tx_power and RSSI.

    ``tx_power_dbm`` is the device's reported transmitter strength
    (semantically: RSSI expected at 1 m). The relationship at free
    space is RSSI = tx_power − 20·log10(d), so d = 10^((tx − rssi)/20).

    This is a deliberately simple estimate. Real BLE propagation
    indoors is closer to a path-loss exponent of 3 and varies with
    body / wall obstruction; the printed value is a vibes-grade
    upper bound, not a measurement. The detail panel labels it
    "rough free-space" so users don't read it as a precise reading.
    """
    if rssi_dbm == 0:
        return None
    try:
        d = 10 ** ((tx_power_dbm - rssi_dbm) / 20.0)
    except OverflowError:
        return None
    if d > 1000 or d < 0:
        return None
    return d


def _rssi_sparkline(samples: list[tuple[datetime, int]]) -> str:
    """Render a per-device RSSI history as a single-line sparkline.

    ``samples`` is a list of ``(timestamp, rssi_dbm)`` pairs as
    captured by :class:`BLEHistory`. Maps each RSSI to one of 9
    Unicode block characters with the highest (least-negative)
    sample as a full block and the lowest as a near-empty block.
    Returns "" when there are fewer than 2 samples — a single dot
    is not a "history" worth drawing.

    Style choice: this is the BLE-detail-modal local helper, not a
    shared sparkline. ``_sigma_sparkline`` covers the events-modal
    σ-over-time chart with binning by absolute time; here we want a
    "last N samples" view that doesn't suffer from gappy buckets
    when the device only just appeared.
    """
    if len(samples) < 2:
        return ""
    blocks = "▁▂▃▄▅▆▇█"
    rssi_values = [s[1] for s in samples]
    lo = min(rssi_values)
    hi = max(rssi_values)
    span = hi - lo
    if span <= 0:
        # Constant RSSI — show a flat line at mid-block height.
        return blocks[len(blocks) // 2] * len(rssi_values)
    out: list[str] = []
    for v in rssi_values:
        idx = int((v - lo) * (len(blocks) - 1) / span)
        idx = max(0, min(len(blocks) - 1, idx))
        out.append(blocks[idx])
    return "".join(out)


def _hex_dump(blob: str, group: int = 2, per_line: int = 16) -> str:
    """Format a hex string as `4c00 1007 7f1f 34f0 5191 58` style.

    ``blob`` is the helper's hex encoding (no separators). ``group``
    is the number of bytes per spaced chunk (2 → uint16-ish). Long
    payloads wrap at ``per_line`` bytes.
    """
    if not blob:
        return ""
    chunks = [blob[i:i + 2] for i in range(0, len(blob), 2)]
    lines: list[str] = []
    for off in range(0, len(chunks), per_line):
        line_chunks = chunks[off:off + per_line]
        pieces: list[str] = []
        for j in range(0, len(line_chunks), group):
            pieces.append("".join(line_chunks[j:j + group]))
        lines.append(" ".join(pieces))
    return "\n".join(lines)


def _scan_row_key(r: ScanResult) -> str:
    """Return a stable selection key for a Wi-Fi scan row.

    Prefers the normalised BSSID (lowercase, separators stripped) so
    sort + churn never moves the cursor off the selected AP. When
    BSSID is redacted by TCC the key falls back to ``ssid#channel``
    (or ``#channel`` for hidden SSIDs). Duplicate redacted keys in a
    rendered table are disambiguated by :func:`_scan_row_keys`.
    """
    if r.bssid:
        return r.bssid.lower().replace(":", "").replace("-", "")
    ssid = r.ssid or ""
    ch = r.channel if r.channel is not None else "?"
    return f"{ssid}#{ch}"


def _scan_row_keys(rows: list[ScanResult]) -> list[str]:
    """Return unique per-row selection keys for an ordered Wi-Fi scan list.

    First occurrence of a base `_scan_row_key` keeps the bare key so
    single-row and unredacted BSSID keys stay unchanged; subsequent
    collisions (e.g. multiple TCC-redacted rows on the same channel)
    receive `#2`, `#3`, ... suffixes so keyboard stepping and row
    highlighting never trap or double-select.
    """
    counts: dict[str, int] = {}
    out: list[str] = []
    for r in rows:
        base = _scan_row_key(r)
        n = counts.get(base, 0) + 1
        counts[base] = n
        out.append(base if n == 1 else f"{base}#{n}")
    return out


def _bonjour_row_key(d) -> str:
    """Return a stable selection key for a Bonjour service-instance.

    Uses the RFC 6763 ``<instance>.<service-type>`` form, which is
    unique on the local link by definition.
    """
    return f"{d.name}.{d.service_type}"


def _is_enterprise(scan: ScanResult) -> bool:
    """Surface-level Enterprise detection from the security label.

    The helper's CoreWLAN-side check (`isEnterpriseOnly`) is the
    source of truth; this is a TUI-side gate so we never push the
    confirm modal for a row the helper would refuse anyway. The
    `_SECURITY` map in `_helper.py` produces labels like
    `"WPA2 Enterprise"` / `"WPA3 Enterprise"`; substring match
    against `"Enterprise"` is the cheapest reliable test.
    """
    s = (scan.security or "")
    return "Enterprise" in s


def _format_reachable(
    last_reachable_at: datetime | None,
    now: datetime,
    *,
    this_sweep_window_s: float = 5.0,
) -> str:
    """Render the Reachable row's value:

    - ``this sweep`` when last reach is within the sweep window
    - ``Xs ago`` for older successful pings
    - ``never`` when ICMP has never replied for this host
    """
    if last_reachable_at is None:
        return t("never")
    delta = (now - last_reachable_at).total_seconds()
    if delta <= this_sweep_window_s:
        return t("this sweep")
    return _format_duration_short(delta) + t(" ago")


def _kv_line(label: str, value: str) -> Text:
    """Helper for ``label  value`` rows in the LANDetailScreen body."""
    line = Text()
    line.append(pad_cells(label, 14), style="bold dim")
    line.append("  ")
    line.append(value, style="white")
    return line


def _presence_age_text(as_of: object, now: datetime) -> str:
    """Relative age of a presence ``as_of`` ISO timestamp, or '' when it
    can't be parsed. ``now`` must be tz-aware (the relay stamps UTC)."""
    if not isinstance(as_of, str):
        return ""
    from datetime import timezone
    try:
        ts = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    ago = (now - ts).total_seconds()
    if ago < 2:
        return t("now")
    return _format_duration_short(ago) + t(" ago")


def _format_presence_line(
    presence: "dict[str, Any] | None",
    *,
    errored: bool,
    now: datetime,
) -> Text:
    """One connected-phone-count line for the pairing screen.

    Honest-number states, each with distinguishing colour:
      - errored        → `↔ Can't confirm connections` (yellow); never a
                         stale or fabricated number.
      - presence None  → `↔ checking connections…` (dim); first poll pending.
      - active == 0    → `↔ No devices connected` (dim); zero is shown, not hidden.
      - active >= 1    → `↔ N devices connected · <age>` (cyan); count is a
                         measurement, rendered in the mono/data face.
    Count-only — the relay carries no device identity.
    """
    line = Text()
    line.append("↔ ", style="dim")
    if errored:
        line.append(t("Can't confirm connections"), style="yellow")
        return line
    if presence is None:
        line.append(t("checking connections…"), style="dim italic")
        return line
    active = presence.get("active", 0)
    if not isinstance(active, int) or active <= 0:
        line.append(t("No devices connected"), style="dim")
        return line
    label = (
        t("1 device connected") if active == 1
        else t("{n} devices connected", n=active)
    )
    line.append(label, style="bold cyan")
    age = _presence_age_text(presence.get("as_of"), now)
    if age:
        line.append("  ·  ", style="dim")
        line.append(age, style="dim")
    return line

