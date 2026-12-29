"""Event-strip, Events modal, baseline-table, and sparkline formatters for the diting TUI."""

from __future__ import annotations

from datetime import datetime, timedelta

from rich.text import Text

from ..environment import (
    APBaseline,
    DEFAULT_SPIKE_MIN_DB,
    DEFAULT_SPIKE_RATIO,
    RFStirEvent,
)
from ..events import (
    BLEDeviceLeftEvent,
    BLEDeviceSeenEvent,
    BonjourServiceLeftEvent,
    BonjourServiceSeenEvent,
    InsightEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LinkStateEvent,
    LossBurstEvent,
    NetworkChangeEvent,
)
from ..i18n import fit_cells, pad_cells, t
from ..insights import format_insight_summary
from ..network import NetworkInventory, band_label, format_bssid
from ..poller import RoamEvent
from .formatters import _ble_display_label, _format_duration_short, _short_vendor

def _events_newest_first(events: list) -> list:
    """Order a ring snapshot newest-first by event timestamp.

    Ring order is *emission* order, which interleaves timestamps:
    presence-gated anonymous BLE adverts deliberately carry their
    first-observed timestamp but emit at gate-clear, while named
    devices emit instantly (see the gate in ``ble.py`` — the JSONL
    answers "when did the device appear"). The modal is where users
    read history, so it sorts by timestamp; the strip and the JSONL
    keep emission order. Stable for equal timestamps, so same-second
    events keep their emission recency.
    """
    return sorted(events, key=lambda ev: ev.timestamp, reverse=True)


def _events_filter_match(event: object, mode: str) -> bool:
    if mode == "all":
        return True
    if mode == "roam":
        return isinstance(event, RoamEvent)
    if mode == "stir":
        return isinstance(event, RFStirEvent)
    if mode == "latency":
        return isinstance(event, (LatencySpikeEvent, LossBurstEvent))
    if mode == "loss":
        return isinstance(event, LossBurstEvent)
    if mode == "link":
        return isinstance(event, (LinkStateEvent, NetworkChangeEvent))
    if mode == "ble":
        return isinstance(event, (BLEDeviceSeenEvent, BLEDeviceLeftEvent))
    if mode == "bonjour":
        return isinstance(
            event, (BonjourServiceSeenEvent, BonjourServiceLeftEvent),
        )
    if mode == "lan":
        return isinstance(
            event,
            (LANHostSeenEvent, LANHostLeftEvent, LANHostDHCPRotationEvent),
        )
    if mode == "insights":
        return isinstance(event, InsightEvent)
    return True


_MODE_PRIORITY = {"co_located": 0, "spatial_channel": 1, "ignored": 2}


def _mode_label(mode: str) -> str:
    """Human-readable translation key for a fusion mode."""
    if mode == "co_located":
        return t("co-located")
    if mode == "spatial_channel":
        return t("spatial channel")
    if mode == "ignored":
        return t("ignored")
    return mode


def _aggregate_baselines(rows: list[APBaseline]) -> list[dict]:
    """Collapse per-BSSID baselines into per-AP groups.

    The same physical AP broadcasts on multiple SSID×band BSSIDs, so
    the raw per-BSSID list repeats each AP up to ~10 times. We group
    by ``location`` (which the monitor already resolves to inventory
    name or stable cluster label) and pick the loudest values across
    each AP's BSSIDs — that is the data point the user actually
    cares about ("is this AP stable?"), not which SSID-name happened
    to fire.
    """
    by_loc: dict[str, list[APBaseline]] = {}
    for r in rows:
        by_loc.setdefault(r.location, []).append(r)

    groups: list[dict] = []
    for location, group_rows in by_loc.items():
        mode = min(
            (r.mode for r in group_rows),
            key=lambda m: _MODE_PRIORITY.get(m, 9),
        )
        baselines = [r.baseline_sigma for r in group_rows
                     if r.baseline_sigma is not None]
        currents = [r.current_sigma for r in group_rows
                    if r.current_sigma is not None]
        rssis = [r.last_rssi for r in group_rows
                 if r.last_rssi is not None]
        groups.append({
            "location": location,
            "mode": mode,
            "bssid_count": len(group_rows),
            "samples": sum(r.samples for r in group_rows),
            "baseline_sigma": (max(baselines) if baselines else None),
            "current_sigma": (max(currents) if currents else None),
            # Closest signal across the AP's radios — max because RSSI
            # is negative dBm.
            "last_rssi": (max(rssis) if rssis else None),
        })
    return groups


def _baseline_table(rows: list[APBaseline]) -> Text:
    """Per-AP σ snapshot for the modal.

    Aggregates BSSIDs back to physical APs (one row per AP), shows
    only APs that have enough samples for a meaningful number, and
    folds the remaining "still warming up" APs into a single footer
    line. Each ready row carries a stable / stirring badge so a
    glance at the table answers "is anything in my space moving?".
    """
    if not rows:
        return Text(t("(no events yet)"), style="dim italic")

    groups = _aggregate_baselines(rows)

    def sort_key(g: dict) -> tuple:
        has_data = (g["baseline_sigma"] is not None
                    or g["current_sigma"] is not None)
        return (
            0 if has_data else 1,
            _MODE_PRIORITY.get(g["mode"], 9),
            -(g["last_rssi"] or -200),
        )
    groups.sort(key=sort_key)

    ready = [g for g in groups
             if g["baseline_sigma"] is not None
             or g["current_sigma"] is not None]
    pending = [g for g in groups
               if g["baseline_sigma"] is None
               and g["current_sigma"] is None]

    text = Text()
    text.append(
        t(
            "σ = RSSI stddev; current σ > baseline ×{ratio} (≥{floor} dB) fires [STIR]",
            ratio=DEFAULT_SPIKE_RATIO,
            floor=int(DEFAULT_SPIKE_MIN_DB),
        )
        + "\n",
        style="dim italic",
    )
    text.append(
        f"  {pad_cells(t('AP'), 22)}  "
        f"{pad_cells(t('mode'), 12)}  "
        f"{pad_cells(t('BSSIDs'), 7)}  "
        f"{pad_cells(t('baseline σ'), 11)}  "
        f"{pad_cells(t('current σ'), 11)}  "
        f"{pad_cells(t('RSSI'), 6)}  "
        f"{t('status')}\n",
        style="bold dim",
    )

    for g in ready:
        # Stirring iff current σ is large enough on its own AND
        # noticeably above the AP's own baseline. Mirrors the
        # firing rule in EnvironmentMonitor.fire_events so the
        # badge agrees with what the events log would say.
        cur = g["current_sigma"]
        base = g["baseline_sigma"]
        stirring = (
            cur is not None
            and cur >= DEFAULT_SPIKE_MIN_DB
            and base is not None
            and cur > base * DEFAULT_SPIKE_RATIO
        )
        status = t("stirring") if stirring else t("stable")
        status_style = "yellow" if stirring else "green"

        base_s = "?" if base is None else f"{base:.1f}"
        cur_s = "?" if cur is None else f"{cur:.1f}"
        rssi_s = "?" if g["last_rssi"] is None else str(g["last_rssi"])

        text.append(
            f"  {fit_cells(g['location'], 22)}  "
            f"{pad_cells(_mode_label(g['mode']), 12)}  "
            f"{g['bssid_count']:>7}  "
            f"{base_s:>11}  "
            f"{cur_s:>11}  "
            f"{rssi_s:>6}  ",
        )
        text.append(f"{status}\n", style=status_style)

    if pending:
        text.append(
            "  "
            + t("({n} APs still collecting samples)", n=len(pending))
            + "\n",
            style="dim italic",
        )

    return text


def _sigma_sparkline(
    history: list[tuple[datetime, float]],
    *,
    now: datetime | None = None,
) -> Text:
    """Render σ over the last hour as a Unicode block sparkline.

    ``history`` is ``[(timestamp, max σ across non-ignored APs)]``
    appended at most once per minute by the TUI's environment-event
    consumer. We bin by absolute time into 30 buckets, each spanning
    2 minutes and ending at ``now`` — so the rightmost block is "the
    last 2 minutes" and the leftmost is "55–60 min ago". Buckets
    that have no samples render as a space; this lets the user see
    at a glance how much actual history backs the chart instead of
    the previous behaviour where 90 s of data was stretched over
    the full bar.

    A trailing legend reports the maximum σ seen in the window plus
    the actual span of data we have, so a freshly-launched session
    correctly says "数据 ~2m" instead of pretending to be a full
    hour.
    """
    if not history:
        return Text(t("(no events yet)"), style="dim italic")
    blocks = " ▁▂▃▄▅▆▇█"
    n_buckets = 30
    bucket_seconds = 120.0  # 2 minutes per bucket → 1 h window
    if now is None:
        now = datetime.now().astimezone()
    # Reference frame: bucket 29 ends at ``now``; bucket 0 starts an
    # hour earlier. Anything older falls off the left.
    cutoff = now - timedelta(seconds=bucket_seconds * n_buckets)
    buckets: list[float | None] = [None] * n_buckets
    for ts, sigma in history:
        if ts < cutoff or ts > now:
            continue
        offset = (now - ts).total_seconds()
        # offset 0 → bucket n-1; offset 60min → bucket 0.
        idx = n_buckets - 1 - int(offset // bucket_seconds)
        idx = max(0, min(n_buckets - 1, idx))
        prior = buckets[idx]
        if prior is None or sigma > prior:
            buckets[idx] = sigma
    in_window = [v for v in buckets if v is not None]
    if not in_window:
        return Text(
            t("(σ history outside the last hour)"),
            style="dim italic",
        )
    max_sigma = max(in_window) or 1.0
    line = Text()
    for v in buckets:
        if v is None:
            line.append(" ")
            continue
        level = int(round(v / max_sigma * 8))
        level = max(0, min(8, level))
        line.append(blocks[level])
    # Span: oldest in-window sample → now. Round down to whole minutes
    # for a calmer label; "数据 ~3m" is more honest than "0.1h".
    earliest = min(
        (ts for ts, _ in history if ts >= cutoff and ts <= now),
        default=now,
    )
    span_min = max(1, int((now - earliest).total_seconds() // 60))
    line.append(
        f"  max σ {max_sigma:.1f} dB  ·  "
        + t("data ~{n}m", n=span_min),
        style="dim",
    )
    return line


def _event_format_line(event: object, inv: NetworkInventory) -> Text | None:
    """Render a single event as a one-line :class:`Text`.

    Returns ``None`` for unsupported event types so the caller can
    skip them rather than crashing.
    """
    if isinstance(event, RoamEvent):
        return _format_roam_event(event, inv)
    if isinstance(event, RFStirEvent):
        return _format_rf_stir_event(event)
    if isinstance(event, LatencySpikeEvent):
        return _format_latency_spike_event(event)
    if isinstance(event, LossBurstEvent):
        return _format_loss_burst_event(event)
    if isinstance(event, LinkStateEvent):
        return _format_link_state_event(event)
    if isinstance(event, NetworkChangeEvent):
        return _format_network_change_event(event)
    if isinstance(event, BLEDeviceSeenEvent):
        return _format_ble_device_seen_event(event)
    if isinstance(event, BLEDeviceLeftEvent):
        return _format_ble_device_left_event(event)
    if isinstance(event, BonjourServiceSeenEvent):
        return _format_bonjour_service_seen_event(event)
    if isinstance(event, BonjourServiceLeftEvent):
        return _format_bonjour_service_left_event(event)
    if isinstance(event, LANHostSeenEvent):
        return _format_lan_host_seen_event(event)
    if isinstance(event, LANHostLeftEvent):
        return _format_lan_host_left_event(event)
    if isinstance(event, LANHostDHCPRotationEvent):
        return _format_lan_host_dhcp_rotation_event(event)
    if isinstance(event, InsightEvent):
        return _format_insight_event(event)
    return None


def _ev_ts(event: object) -> str:
    """Render the event timestamp as the operator's local-clock time.

    Event constructors throughout the project use
    ``datetime.now(timezone.utc)`` for the ``timestamp`` field —
    UTC-aware datetimes. Without an explicit ``.astimezone()`` the
    UTC value gets formatted as-is and shows up offset by the
    system's TZ delta from UTC (8 h in CN). Matching the JSONL
    ``_iso`` helper's convention keeps the in-UI timestamp aligned
    with the title-bar clock and with the logged JSONL ``ts``.

    Naive datetimes fall through ``.astimezone()`` unchanged (it
    treats them as local), preserving any in-test fixtures that
    use naive `datetime(...)` objects.
    """
    ts = event.timestamp  # type: ignore[union-attr]
    return ts.astimezone().strftime("%H:%M:%S")


def _group_consecutive_ble_seen(
    events: list[object],
) -> list[tuple[object, int, "BLEDeviceSeenEvent | None"]]:
    """Run-length-encode consecutive `BLEDeviceSeenEvent`s in
    ``events`` that share the same ``(vendor, name_label)`` tuple.

    Returns a list of ``(representative_event, count, latest_event)``
    triples preserving original event order. For non-BLE-seen events
    and standalone BLE-seen events, ``count == 1`` and
    ``latest_event is None``. Render-only — the input list is never
    mutated and the underlying EventRing / JSONL log are unchanged.
    """
    out: list[tuple[object, int, BLEDeviceSeenEvent | None]] = []
    run: list[BLEDeviceSeenEvent] = []
    run_key: tuple[str | None, str, bool] | None = None

    def flush() -> None:
        if not run:
            return
        if len(run) == 1:
            out.append((run[0], 1, None))
        else:
            earliest = min(run, key=lambda e: e.timestamp)
            latest = max(run, key=lambda e: e.timestamp)
            out.append((earliest, len(run), latest))
        run.clear()

    for ev in events:
        if isinstance(ev, BLEDeviceSeenEvent):
            key = (ev.vendor, _ble_seen_name_label(ev), bool(ev.at_launch))
            if run and key == run_key:
                run.append(ev)
                continue
            flush()
            run.append(ev)
            run_key = key
        else:
            flush()
            run_key = None
            out.append((ev, 1, None))
    flush()
    return out


class _CensusFold:
    """Render-only marker for a contiguous run of at-launch BLE-seen
    groups folded into one expandable summary in `EventsScreen`.

    The startup census — every device already in range when diting
    launches — fires a burst of `BLEDeviceSeenEvent`s tagged
    `at_launch=True`. Folding them into one row keeps the genuine
    mid-session transitions from being buried, without hiding
    anything: the run expands on Enter and the JSONL log keeps every
    event.
    """

    __slots__ = ("groups", "total")

    def __init__(
        self,
        groups: list[tuple[object, int, "BLEDeviceSeenEvent | None"]],
        total: int,
    ) -> None:
        self.groups = groups   # the inner (rep, count, latest) triples
        self.total = total     # device count = sum of the triples' counts


def _fold_at_launch_census(
    grouped: list[tuple[object, int, "BLEDeviceSeenEvent | None"]],
) -> list[object]:
    """Fold all at-launch `BLEDeviceSeenEvent` groups in ``grouped`` into a
    single `_CensusFold`.

    Because presence-gated `at_launch` events carry backdated `first_seen`
    timestamps while connected peripherals and post-warmup arrivals carry
    later/interleaved timestamps, `at_launch` groups can be separated by
    non-census rows after chronological sorting. Consolidating them into
    one fold anchored at the oldest census position prevents fragmented
    duplicate `session start` rows. A lone at-launch device (total < 2)
    passes through unchanged. Render-only: the underlying ring and JSONL
    log are untouched.
    """
    census: list[tuple[object, int, BLEDeviceSeenEvent | None]] = []
    last_census_out_idx: int | None = None
    non_census: list[object] = []

    for rep, count, latest in grouped:
        if isinstance(rep, BLEDeviceSeenEvent) and rep.at_launch:
            census.append((rep, count, latest))
            last_census_out_idx = len(non_census)
            continue
        non_census.append((rep, count, latest))

    if not census:
        return non_census

    total = sum(c for _, c, _ in census)
    insert_at = last_census_out_idx if last_census_out_idx is not None else len(non_census)
    if total >= 2:
        non_census.insert(insert_at, _CensusFold(census, total))
    else:
        non_census[insert_at:insert_at] = census
    return non_census


def _format_census_summary(fold: _CensusFold, *, expanded: bool) -> Text:
    """Render the at-launch census summary row: a count + a top-3
    vendor breakdown + an inline expand/collapse hint. Vendors are
    bucketed by the same label as the per-row vendor slot, so silent
    devices aggregate under `(anonymous)`.
    """
    counts: dict[str, int] = {}
    order: list[str] = []
    for rep, count, _ in fold.groups:
        label = _ble_event_vendor_label(
            rep.vendor, rep.name, rep.device_type,
            rep.device_class, rep.service_categories,
        )
        if label not in counts:
            counts[label] = 0
            order.append(label)
        counts[label] += count
    ranked = sorted(order, key=lambda lbl: (-counts[lbl], lbl))
    breakdown = "  ·  ".join(f"{lbl} ×{counts[lbl]}" for lbl in ranked[:3])
    if len(ranked) > 3:
        breakdown += "  ·  …"

    line = Text()
    line.append(t("session start"), style="bold cyan")
    line.append("  ·  ", style="dim")
    line.append(t("{n} devices already present", n=fold.total), style="white")
    if breakdown:
        line.append(f"  ({breakdown})", style="dim")
    hint = t("enter to collapse") if expanded else t("enter to expand")
    line.append(f"   [{hint}]", style="dim italic")
    return line


def _ble_event_is_silent(
    vendor: str | None,
    name: str | None,
    device_type: str | None,
    device_class: str | None,
    service_categories: tuple[str, ...],
) -> bool:
    """Approximate `is_silent_device` from a BLE transition event's own
    fields — the broadcast carried zero identifying info. The event
    lacks raw `vendor_id` / service UUIDs, but `vendor` already folds
    `vendor_id` and `service_categories` is the resolved form, so the
    only divergence is a company-id present-but-unresolved, which
    renders `(unknown)` (the conservative, non-anonymous side).
    """
    return (
        not vendor
        and not name
        and not device_type
        and not device_class
        and not service_categories
    )


# Cap for the event-line vendor slot. The BLE *list* caps its vendor
# cell at _COL_BLE_VENDOR (18) with padding; the event line is free-flow
# so it caps truncate-only at a slightly more generous width — enough
# for real names like `RESIDEO TECHNOLOGIES, INC.` (26) while still
# bounding a 48-char unaliased IEEE registrant.
_BLE_EVENT_VENDOR_MAX = 28


def _ble_event_vendor_label(
    vendor: str | None,
    name: str | None,
    device_type: str | None,
    device_class: str | None,
    service_categories: tuple[str, ...],
) -> str:
    """Vendor-slot text for a BLE event line, mirroring the BLE list
    vendor cell: the resolved vendor (through the same display-alias
    map the list uses, so one device never shows two names across
    surfaces — `Huami`, not the raw IEEE registrant), capped to
    `_BLE_EVENT_VENDOR_MAX` cells with a visible ellipsis when it
    overflows so an unaliased long-tail registrant does not dominate
    the line; else `(anonymous)` when the device is truly silent, else
    `(unknown)`.
    """
    if vendor:
        display = _short_vendor(vendor)
        # Truncate-only (rstrip the padding fit_cells adds): the event
        # line is free-flow, not a fixed column, so no trailing pad.
        return fit_cells(display, _BLE_EVENT_VENDOR_MAX, ellipsis=True).rstrip()
    if _ble_event_is_silent(vendor, name, device_type, device_class,
                            service_categories):
        return t("(anonymous)")
    return t("(unknown)")


def _ble_seen_name_label(event: BLEDeviceSeenEvent) -> str:
    """Locale-stable name-slot label used for both display and the
    EventsScreen consecutive-duplicate grouping. Runs the shared
    cascade so different rotating-ID strings collapse under one
    `(rotating ID)` group and a decoded `iPhone` groups apart from a
    truly-silent `(unknown)`.
    """
    text, _ = _ble_display_label(
        event.name, event.device_type, event.device_class,
    )
    return text


def _ble_event_vendor_and_name(vendor: str, name: str) -> str:
    """Format `vendor · name`, collapsing redundant brand prefixes such as
    `HUAWEI · Huawei Nearby`, `Bose · Bose audio`, or `Apple, Inc. · Apple Continuity`."""
    root = vendor.split(",")[0].split()[0].strip().lower()
    if len(root) >= 3 and name.lower().startswith(root + " "):
        return name
    return f"{vendor}  ·  {name}"


def _format_ble_device_seen_event(
    event: BLEDeviceSeenEvent,
    *,
    count: int = 1,
    latest: BLEDeviceSeenEvent | None = None,
) -> Text:
    """Render one BLE-seen row.

    The optional ``count`` / ``latest`` parameters drive the
    EventsScreen modal's consecutive-duplicate grouping. When
    ``count >= 2``, the row gains a ``  ×N  → HH:MM:SS`` suffix
    pointing at the most-recent event in the run; the leading
    timestamp stays on the earliest. The JSONL log and per-event
    EventsPanel render path keep calling this with the default
    ``count=1`` so neither is affected.
    """
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[BLE]") + "  ", style="bold blue")
    line.append(t("device seen: "), style="white")
    vendor = _ble_event_vendor_label(
        event.vendor, event.name, event.device_type,
        event.device_class, event.service_categories,
    )
    name, _ = _ble_display_label(
        event.name, event.device_type, event.device_class,
    )
    line.append(_ble_event_vendor_and_name(vendor, name), style="white")
    if count >= 2:
        line.append(t("  ×{n}", n=count), style="cyan")
        if latest is not None and latest is not event and _ev_ts(latest) != _ev_ts(event):
            line.append(f"  → {_ev_ts(latest)}", style="dim")
    return line


def _format_ble_device_left_event(event: BLEDeviceLeftEvent) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[BLE]") + "  ", style="blue")
    line.append(t("device left: "), style="white")
    vendor = _ble_event_vendor_label(
        event.vendor, event.name, event.device_type,
        event.device_class, event.service_categories,
    )
    name, _ = _ble_display_label(
        event.name, event.device_type, event.device_class,
    )
    duration = _format_duration_short(event.seen_for_seconds)
    line.append(f"{_ble_event_vendor_and_name(vendor, name)}  ·  {duration}", style="dim")
    return line


def _format_bonjour_service_seen_event(event: BonjourServiceSeenEvent) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[BJ]") + "  ", style="bold green")
    line.append(t("service seen: "), style="white")
    cat = t(event.category) if event.category else t("(unknown)")
    host = event.host or t("(anonymous)")
    line.append(f"{cat}  ·  {host}", style="white")
    return line


def _format_bonjour_service_left_event(event: BonjourServiceLeftEvent) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[BJ]") + "  ", style="green")
    line.append(t("service left: "), style="white")
    cat = t(event.category) if event.category else t("(unknown)")
    host = event.host or t("(anonymous)")
    duration = _format_duration_short(event.seen_for_seconds)
    line.append(f"{cat}  ·  {host}  ·  {duration}", style="dim")
    return line


def _format_lan_host_seen_event(event: LANHostSeenEvent) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[LAN]") + "  ", style="bold cyan")
    line.append(t("host seen: "), style="white")
    vendor = event.vendor or (
        t("(random MAC)") if event.is_randomised_mac else t("(unknown)")
    )
    name = event.bonjour_name or event.hostname or event.ip
    line.append(f"{vendor}  ·  {name}", style="white")
    return line


def _format_lan_host_left_event(event: LANHostLeftEvent) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[LAN]") + "  ", style="cyan")
    line.append(t("host left: "), style="white")
    vendor = event.vendor or (
        t("(random MAC)") if event.is_randomised_mac else t("(unknown)")
    )
    name = event.bonjour_name or event.hostname or event.ip
    duration = _format_duration_short(event.seen_for_seconds)
    line.append(f"{vendor}  ·  {name}  ·  {duration}", style="dim")
    return line


def _format_lan_host_dhcp_rotation_event(
    event: LANHostDHCPRotationEvent,
) -> Text:
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    line.append(t("[LAN]") + "  ", style="cyan")
    vendor = event.vendor or t("(unknown)")
    name = event.bonjour_name or event.hostname or event.mac
    line.append(f"{vendor}  ·  {name}", style="white")
    line.append(t(" moved "), style="dim")
    line.append(f"{event.previous_ip} → {event.new_ip}", style="yellow")
    return line


def _format_roam_event(event: RoamEvent, inv: NetworkInventory) -> Text:
    ts = _ev_ts(event)
    prev = format_bssid(event.previous_bssid, event.previous_channel, inv)
    new = format_bssid(event.new_bssid, event.new_channel, inv)
    if inv.is_same_ap(event.previous_bssid, event.new_bssid):
        ap = inv.resolve(event.new_bssid) or t("same AP")
        prev_band = band_label(event.previous_channel) or "?"
        new_band = band_label(event.new_channel) or "?"
        tag = t(
            "[band switch on {ap}: {prev_band} -> {new_band}]",
            ap=ap, prev_band=prev_band, new_band=new_band,
        )
        style = "yellow"
    else:
        tag = t("[inter-AP roam]")
        style = "bold magenta"
    line = Text()
    line.append(f"{ts}  ", style="dim")
    line.append(t("[ROAM]") + "  ", style="bold magenta")
    line.append(f"{prev}  ->  {new}   ", style="white")
    line.append(tag, style=style)
    ssid_segment = _roam_event_ssid_segment(event)
    if ssid_segment:
        line.append("   ", style="dim")
        line.append(ssid_segment, style="cyan")
    return line


def _roam_event_ssid_segment(event: RoamEvent) -> str:
    """Render the SSID half of a roam event line, or ``""`` when both
    sides are missing (None or hidden).

    - Same SSID on both sides (band switch within an ESS, common
      inter-AP roam within a single network) → ``SSID: <name>``.
    - Different SSIDs → ``SSID: <prev> → <new>``.
    - Both unknown (None) or both hidden ("") → empty string so the
      caller can skip the segment cleanly.
    """
    prev = event.previous_ssid or None
    new = event.new_ssid or None
    if prev is None and new is None:
        return ""
    if prev == new and prev is not None:
        return t("SSID: {ssid}", ssid=prev)
    return t(
        "SSID: {prev} -> {new}",
        prev=prev if prev else t("(unknown)"),
        new=new if new else t("(unknown)"),
    )


def _format_rf_stir_event(event: RFStirEvent) -> Text:
    ts = _ev_ts(event)
    line = Text()
    line.append(f"{ts}  ", style="dim")
    style = "bold yellow" if event.confidence == "high" else "yellow"
    line.append(t("[STIR]") + "  ", style=style)
    line.append(t("RF stir at {location}", location=event.location), style="white")
    # Confidence is an enum ("high" / "medium" / "low") that previously
    # rendered raw English even under DITING_LANG=zh — surfaced by the
    # 2026-05-11 tui-audit. Catalog now carries 高 / 中 / 低; t() picks
    # the right side per active language.
    line.append(
        f"  σ {event.magnitude_db:.1f} dB  ·  {t(event.confidence)}",
        style="dim",
    )
    if event.ssid:
        line.append("  ·  " + t("SSID {ssid}", ssid=event.ssid), style="cyan")
    return line


def _format_latency_spike_event(event: LatencySpikeEvent) -> Text:
    ts = _ev_ts(event)
    line = Text()
    line.append(f"{ts}  ", style="dim")
    line.append(t("[LATENCY]") + "  ", style="bold red")
    line.append(
        t("{target} latency spike: {ms} ms",
          target=event.target, ms=int(round(event.rtt_ms))),
        style="red",
    )
    if event.loss_pct:
        # The "% loss" suffix used to render raw English under
        # DITING_LANG=zh because it sat in a bare f-string. Catalog
        # already has "{loss}% loss" → "丢包 {loss}%" used by the
        # diagnostic Link row; re-use that key here.
        line.append(
            "  ·  " + t("{loss}% loss",
                        loss=int(round(event.loss_pct))),
            style="dim",
        )
    return line


def _format_loss_burst_event(event: LossBurstEvent) -> Text:
    ts = _ev_ts(event)
    line = Text()
    line.append(f"{ts}  ", style="dim")
    line.append(t("[LOSS]") + "  ", style="bold red")
    line.append(
        t("{target} loss burst: {loss}%",
          target=event.target, loss=int(round(event.loss_pct))),
        style="red",
    )
    return line


def _format_link_state_event(event: LinkStateEvent) -> Text:
    ts = _ev_ts(event)
    line = Text()
    line.append(f"{ts}  ", style="dim")
    line.append(t("[LINK]") + "  ", style="bold cyan")
    if event.state == "associated":
        line.append(t("associated to {ssid}", ssid=event.ssid or "?"), style="white")
    else:
        line.append(t("disassociated"), style="white")
    return line


def _format_network_change_event(event: NetworkChangeEvent) -> Text:
    ts = _ev_ts(event)
    line = Text()
    line.append(f"{ts}  ", style="dim")
    line.append(t("[NET]") + "  ", style="bold cyan")
    prev = event.previous_router_ip or "?"
    new = event.new_router_ip or "?"
    line.append(t("network changed: {prev} → {new}", prev=prev, new=new), style="white")
    if event.new_ssid:
        line.append("  ·  " + t("SSID: {ssid}", ssid=event.new_ssid), style="cyan")
    return line


def _format_insight_event(event: InsightEvent) -> Text:
    # Threats (critical) render as a distinct [THREAT] row; operational insights
    # colour by severity: warn = red, note = yellow, info = dim cyan.
    line = Text()
    line.append(f"{_ev_ts(event)}  ", style="dim")
    if event.severity == "critical":
        line.append(t("[THREAT]") + "  ", style="bold red")
        line.append(
            format_insight_summary(event.code, event.detail), style="bold red",
        )
        return line
    label_style = {
        "warn": "bold red", "note": "bold yellow",
    }.get(event.severity, "bold cyan")
    body_style = {"warn": "red", "note": "yellow"}.get(event.severity, "white")
    line.append(t("[INSIGHT]") + "  ", style=label_style)
    line.append(format_insight_summary(event.code, event.detail), style=body_style)
    return line

