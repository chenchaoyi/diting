"""Single-pass event aggregators and top-level ``analyze()`` entry point."""

from __future__ import annotations

import bisect
import math
import statistics
from dataclasses import replace
from datetime import date as _date
from datetime import datetime, timedelta
from typing import Any

from . import parsing as _parsing
from .heuristics import _run_heuristics
from .models import (
    _CONCENTRATION_HOURS,
    _DWELL_RESIDENT_S,
    _DWELL_TRANSIENT_S,
    _LONG_SPAN,
    _MONITOR_EVENT_TYPES,
    _RESIDENT_HOURS_FLOOR,
    _RESIDENT_HOURS_FRAC,
    ConnectionQualitySummary,
    CoverageSummary,
    DailyCount,
    DwellSummary,
    HourlyRhythm,
    NeighborSummary,
    NetworkAggregate,
    PopulationSummary,
    Report,
    TopBLE,
    TopBSSID,
    TopContributors,
    TopLAN,
)

# Precomputed reverse index from event type -> tuple of monitor signal names.
_EVENT_TYPE_TO_SIGNALS: dict[str, tuple[str, ...]] = {}
for _sig, _types in _MONITOR_EVENT_TYPES.items():
    for _t in _types:
        _EVENT_TYPE_TO_SIGNALS[_t] = _EVENT_TYPE_TO_SIGNALS.get(_t, ()) + (_sig,)


# ---------- stateful single-pass accumulators ----------


def _finite_num(val: Any) -> float | None:
    """Return finite float for numeric values, rejecting bool / NaN / Inf."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _str_or(val: Any, default: str = "") -> str:
    return val if isinstance(val, str) and val else default


def _opt_str(val: Any) -> str | None:
    return val if isinstance(val, str) and val else None


class _CoverageAcc:
    __slots__ = ("manifest", "permissions", "counts")

    def __init__(self) -> None:
        self.manifest: dict[str, Any] | None = None
        self.permissions: dict[str, Any] = {}
        self.counts: dict[str, int] = {}

    def feed(self, ev: dict[str, Any], kind: Any) -> None:
        if (
            self.manifest is None
            and kind == "session_meta"
            and isinstance(ev.get("monitors"), dict)
        ):
            self.manifest = ev["monitors"]
            raw_perms = ev.get("permissions")
            self.permissions = raw_perms if isinstance(raw_perms, dict) else {}
        signals = _EVENT_TYPE_TO_SIGNALS.get(kind)
        if signals:
            for sig in signals:
                self.counts[sig] = self.counts.get(sig, 0) + 1

    def finalize(self) -> CoverageSummary | None:
        if self.manifest is None:
            return None
        signal_events = {s: self.counts.get(s, 0) for s in self.manifest}
        return CoverageSummary(
            monitors=self.manifest,
            permissions=self.permissions,
            signal_events=signal_events,
        )


class _ConnectionQualityAcc:
    __slots__ = ("rssis", "snrs", "last", "last_ls")

    def __init__(self) -> None:
        self.rssis: list[int] = []
        self.snrs: list[int] = []
        self.last: dict[str, Any] = {}
        self.last_ls: dict[str, Any] = {}

    def feed(self, ev: dict[str, Any], kind: Any) -> None:
        if kind not in ("link_state", "link_sample"):
            return
        q = ev.get("quality")
        if not isinstance(q, dict):
            return
        rssi = _finite_num(q.get("rssi_dbm"))
        if rssi is not None:
            self.rssis.append(int(rssi))
        snr = _finite_num(q.get("snr_db"))
        if snr is not None:
            self.snrs.append(int(snr))
        self.last = q
        if kind == "link_state" and ev.get("state") == "associated":
            self.last_ls = ev

    def finalize(self) -> ConnectionQualitySummary | None:
        if not self.rssis and not self.last:
            return None

        def _p50(xs: list[int]) -> int | None:
            return int(statistics.median(xs)) if xs else None

        return ConnectionQualitySummary(
            ssid=_opt_str(self.last_ls.get("ssid")),
            bssid=_opt_str(self.last_ls.get("bssid")),
            security=_opt_str(self.last_ls.get("security")),
            channel=self.last.get("channel") if isinstance(self.last.get("channel"), int) and not isinstance(self.last.get("channel"), bool) else None,
            channel_band=_opt_str(self.last.get("channel_band")),
            phy_mode=_opt_str(self.last.get("phy_mode")),
            rssi_p50=_p50(self.rssis),
            rssi_min=min(self.rssis) if self.rssis else None,
            rssi_max=max(self.rssis) if self.rssis else None,
            snr_p50=_p50(self.snrs),
            samples=len(self.rssis),
        )


class _NeighborsAcc:
    __slots__ = ("latest", "samples")

    def __init__(self) -> None:
        self.latest: dict[str, Any] | None = None
        self.samples = 0

    def feed(self, ev: dict[str, Any], kind: Any) -> None:
        if kind == "scan_summary":
            self.latest = ev
            self.samples += 1

    def finalize(self) -> NeighborSummary | None:
        if self.latest is None:
            return None
        return NeighborSummary(
            neighbor_count=self.latest.get("neighbor_count"),
            co_channel_count=self.latest.get("co_channel_count"),
            current_channel=self.latest.get("current_channel"),
            samples=self.samples,
        )


class _BleDwellAcc:
    __slots__ = ("dwells",)

    def __init__(self) -> None:
        self.dwells: list[float] = []

    def feed(self, ev: dict[str, Any], kind: Any) -> None:
        if kind == "ble_device_left":
            val = _finite_num(ev.get("seen_for_seconds"))
            if val is not None and val >= 0:
                self.dwells.append(val)

    def finalize(self) -> DwellSummary | None:
        if not self.dwells:
            return None
        dwells = sorted(self.dwells)
        p90 = dwells[min(len(dwells) - 1, (len(dwells) * 9) // 10)]
        return DwellSummary(
            n=len(dwells),
            p50_s=statistics.median(dwells),
            p90_s=p90,
            transient=sum(1 for d in dwells if d < _DWELL_TRANSIENT_S),
            lingering=sum(
                1 for d in dwells if _DWELL_TRANSIENT_S <= d < _DWELL_RESIDENT_S
            ),
            resident=sum(1 for d in dwells if d >= _DWELL_RESIDENT_S),
        )


class _BlePopulationAcc:
    __slots__ = ("hours_by_key", "unkeyable", "spanned", "any_ble")

    def __init__(self) -> None:
        self.hours_by_key: dict[str, set[tuple[Any, int]]] = {}
        self.unkeyable = 0
        self.spanned: set[tuple[Any, int]] = set()
        self.any_ble = False

    def feed(
        self,
        ev: dict[str, Any],
        kind: Any,
        ts: datetime | None,
        *,
        stable_key: str | None = None,
        key_computed: bool = False,
    ) -> None:
        if kind == "ble_device_left":
            if ts is None:
                return
            dwell_s = _finite_num(ev.get("seen_for_seconds"))
            if dwell_s is None or dwell_s < 3600.0:
                return
            key = stable_key if key_computed else _parsing._ble_stable_key(ev)
            if key is None:
                return
            capped_s = min(dwell_s, 7 * 86400.0)
            start = ts - timedelta(seconds=capped_s)
            slots = self.hours_by_key.setdefault(key, set())
            cur = start.replace(minute=0, second=0, microsecond=0)
            end_hr = ts.replace(minute=0, second=0, microsecond=0)
            while cur <= end_hr:
                slots.add((cur.date(), cur.hour))
                cur += timedelta(hours=1)
            return
        if kind != "ble_device_seen":
            return
        self.any_ble = True
        if ts is None:
            return
        slot = (ts.date(), ts.hour)
        self.spanned.add(slot)
        key = stable_key if key_computed else _parsing._ble_stable_key(ev)
        if key is None:
            self.unkeyable += 1
            return
        self.hours_by_key.setdefault(key, set()).add(slot)

    def finalize(self) -> PopulationSummary | None:
        if not self.any_ble:
            return None
        resident_cut = max(
            _RESIDENT_HOURS_FLOOR,
            int(len(self.spanned) * _RESIDENT_HOURS_FRAC),
        )
        residents = sum(
            1 for hs in self.hours_by_key.values() if len(hs) >= resident_cut
        )
        passersby = sum(
            1 for hs in self.hours_by_key.values() if len(hs) == 1
        )
        return PopulationSummary(
            distinct_devices=len(self.hours_by_key),
            residents=residents,
            passersby=passersby,
            unkeyable_sightings=self.unkeyable,
        )


class _PerNetworkAcc:
    __slots__ = ("ctx", "records")

    def __init__(self) -> None:
        self.ctx: list[tuple[datetime, str | None, str | None]] = []
        self.records: list[tuple[datetime, str, str | None]] = []

    def feed(self, ev: dict[str, Any], kind: Any, ts: datetime | None) -> None:
        if ts is None:
            return
        if kind in ("connection_update", "link_state"):
            state = ev.get("state")
            if state == "associated":
                self.ctx.append((ts, _opt_str(ev.get("bssid")), _opt_str(ev.get("ssid"))))
            elif state == "disassociated":
                self.ctx.append((ts, None, None))
        elif kind == "roam":
            new_bssid = _opt_str(ev.get("new_bssid"))
            new_ssid = _opt_str(ev.get("new_ssid")) or _opt_str(ev.get("ssid"))
            if new_bssid or new_ssid:
                self.ctx.append((ts, new_bssid, new_ssid))
        self.records.append(
            (
                ts,
                _str_or(kind, "unknown"),
                _opt_str(ev.get("new_bssid")) or _opt_str(ev.get("bssid")),
            )
        )

    def finalize(self) -> tuple[NetworkAggregate, ...]:
        self.ctx.sort(key=lambda item: item[0])
        ctx_ts = [item[0] for item in self.ctx]

        buckets: dict[tuple[str | None, str | None], dict[str, int]] = {}
        totals: dict[tuple[str | None, str | None], int] = {}
        for ts, typ, ev_bssid in self.records:
            idx = bisect.bisect_right(ctx_ts, ts) - 1
            if idx >= 0:
                bssid, ssid = self.ctx[idx][1], self.ctx[idx][2]
            else:
                bssid, ssid = None, None
            # Only link/connection/roam events carry the host's own active BSSID;
            # neighbor-AP events like `rf_stir` carry a neighbor BSSID and must
            # stay attributed to the active associated network rather than
            # fabricating phantom `<active_ssid> (<neighbor_bssid>)` entries.
            if ev_bssid and (
                typ in ("connection_update", "link_state", "link_sample", "roam")
                or (bssid is None and ssid is None)
            ):
                bssid = ev_bssid
            key = (bssid, ssid)
            bucket = buckets.setdefault(key, {})
            bucket[typ] = bucket.get(typ, 0) + 1
            totals[key] = totals.get(key, 0) + 1

        out: list[NetworkAggregate] = []
        for key, total in totals.items():
            bssid, ssid = key
            if bssid is None and ssid is None:
                label = "(unknown network)"
            elif ssid:
                label = f"{ssid}" + (f" ({bssid})" if bssid else "")
            else:
                label = bssid or "(unknown network)"
            out.append(NetworkAggregate(
                network_label=label,
                bssid=bssid,
                total=total,
                counts_by_type=buckets[key],
                ssid=ssid,
            ))
        out.sort(key=lambda n: n.total, reverse=True)
        return tuple(out)


class _TopContributorsAcc:
    __slots__ = ("bssid_roam", "bssid_stir", "ble_seen", "lan_rotate")

    def __init__(self) -> None:
        self.bssid_roam: dict[str, int] = {}
        self.bssid_stir: dict[str, int] = {}
        self.ble_seen: dict[str, dict[str, Any]] = {}
        self.lan_rotate: dict[str, dict[str, Any]] = {}

    def feed(
        self,
        ev: dict[str, Any],
        kind: Any,
        *,
        stable_key: str | None = None,
        key_computed: bool = False,
    ) -> None:
        if kind == "roam":
            b = _opt_str(ev.get("new_bssid"))
            if b:
                self.bssid_roam[b] = self.bssid_roam.get(b, 0) + 1
        elif kind == "rf_stir":
            b = _opt_str(ev.get("bssid"))
            if b:
                self.bssid_stir[b] = self.bssid_stir.get(b, 0) + 1
        elif kind == "ble_device_seen":
            key = stable_key if key_computed else _parsing._ble_stable_key(ev)
            if isinstance(key, str) and key:
                entry = self.ble_seen.setdefault(key, {"count": 0})
                entry["count"] += 1
                entry["name"] = entry.get("name") or _opt_str(ev.get("name"))
                entry["vendor"] = entry.get("vendor") or _opt_str(ev.get("vendor"))
        elif kind == "lan_host_dhcp_rotation":
            mac = _opt_str(ev.get("mac"))
            if mac:
                entry = self.lan_rotate.setdefault(mac, {"count": 0})
                entry["count"] += 1
                entry["vendor"] = entry.get("vendor") or _opt_str(ev.get("vendor"))
                entry["bonjour_name"] = (
                    entry.get("bonjour_name") or _opt_str(ev.get("bonjour_name"))
                )
                entry["hostname"] = entry.get("hostname") or _opt_str(ev.get("hostname"))
                entry["ip"] = (
                    entry.get("ip")
                    or _opt_str(ev.get("new_ip"))
                    or _opt_str(ev.get("ip"))
                )

    def finalize(self, *, n: int = 10) -> TopContributors:
        all_bssids = set(self.bssid_roam) | set(self.bssid_stir)
        bssids = sorted(
            all_bssids,
            key=lambda b: self.bssid_roam.get(b, 0) + self.bssid_stir.get(b, 0),
            reverse=True,
        )[:n]
        top_bssids = tuple(
            TopBSSID(
                bssid=b,
                label=b,
                roam_count=self.bssid_roam.get(b, 0),
                stir_count=self.bssid_stir.get(b, 0),
            )
            for b in bssids
        )

        ble_sorted = sorted(
            self.ble_seen.items(), key=lambda kv: kv[1]["count"], reverse=True,
        )[:n]
        top_ble = tuple(
            TopBLE(
                identifier=key,
                label=" · ".join(
                    p for p in (entry.get("vendor"), entry.get("name"))
                    if p
                ) or key,
                seen_count=entry["count"],
            )
            for key, entry in ble_sorted
        )

        lan_sorted = sorted(
            self.lan_rotate.items(),
            key=lambda kv: kv[1]["count"],
            reverse=True,
        )[:n]
        top_lan = tuple(
            TopLAN(
                mac=mac,
                label=" · ".join(
                    p for p in (
                        entry.get("vendor"),
                        entry.get("bonjour_name") or entry.get("hostname"),
                        entry.get("ip"),
                    ) if p
                ) or mac,
                rotation_count=entry["count"],
            )
            for mac, entry in lan_sorted
        )

        return TopContributors(
            bssids=top_bssids,
            ble_identifiers=top_ble,
            lan_hosts=top_lan,
        )


_MAX_DAILY_TREND_SPAN_DAYS = 366


def _finalize_daily_trend(daily: dict[str, int]) -> tuple[DailyCount, ...]:
    if not daily:
        return ()
    first = min(daily.keys())
    last = max(daily.keys())
    cur = _date.fromisoformat(first)
    end = _date.fromisoformat(last)
    if (end - cur).days > _MAX_DAILY_TREND_SPAN_DAYS:
        # Guard against a corrupt epoch/future timestamp (e.g. 1970-01-01)
        # creating tens of thousands of synthetic zero-count calendar rows.
        series = [(k, daily[k]) for k in sorted(daily.keys())]
    else:
        one_day = timedelta(days=1)
        series = []
        while cur <= end:
            key = cur.isoformat()
            series.append((key, daily.get(key, 0)))
            cur = cur + one_day

    out: list[DailyCount] = []
    window: list[int] = []
    for d, total in series:
        window.append(total)
        if len(window) > 7:
            window.pop(0)
        avg = sum(window) / len(window)
        out.append(DailyCount(date=d, total=total, rolling_7d_avg=avg))
    return tuple(out)


# ---------- standalone public aggregators ----------


def aggregate_coverage(events: list[dict[str, Any]]) -> CoverageSummary | None:
    """Read the `monitors` manifest + `permissions` from the session_meta
    event and count observed events per signal, so the renderer can frame
    silence ("monitored & quiet" vs "not observed"). None when no manifest."""
    acc = _CoverageAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"))
    return acc.finalize()


def aggregate_connection_quality(
    events: list[dict[str, Any]],
) -> ConnectionQualitySummary | None:
    """Aggregate `quality` objects from link_state + link_sample into an RSSI /
    SNR distribution + the steady channel / band / PHY. None when no quality."""
    acc = _ConnectionQualityAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"))
    return acc.finalize()


def aggregate_neighbors(
    events: list[dict[str, Any]],
) -> NeighborSummary | None:
    """Latest scan_summary reading + sample count. None when none present."""
    acc = _NeighborsAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"))
    return acc.finalize()


def aggregate_ble_dwell(events: list[dict[str, Any]]) -> DwellSummary | None:
    """Dwell distribution from ``ble_device_left.seen_for_seconds``.
    Returns None when there are no usable left events."""
    acc = _BleDwellAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"))
    return acc.finalize()


def aggregate_ble_population(
    events: list[dict[str, Any]],
) -> PopulationSummary | None:
    """Distinct physical BLE devices + a resident-vs-passer-by split,
    keyed on the stable familiarity ladder. Returns None with no BLE
    sightings."""
    acc = _BlePopulationAcc()
    for ev in events:
        kind = ev.get("type")
        if kind != "ble_device_seen":
            continue
        acc.feed(ev, kind, _parsing._parse_ts(ev.get("ts", "")))
    return acc.finalize()


def aggregate_hourly_rhythm(
    hour_of_day: dict[int, dict[str, int]], category: str,
) -> HourlyRhythm | None:
    """Peak / quiet hour + busiest-few-hours concentration for one event
    category, from the already-computed hour buckets. None when the
    category has no events."""
    counts = {h: hour_of_day.get(h, {}).get(category, 0) for h in range(24)}
    total = sum(counts.values())
    if total == 0:
        return None
    active = {h: n for h, n in counts.items() if n > 0}
    peak_hour = max(active, key=lambda h: active[h])
    quiet_hour = min(active, key=lambda h: active[h])
    top = sorted(active.values(), reverse=True)[:_CONCENTRATION_HOURS]
    return HourlyRhythm(
        category=category,
        peak_hour=peak_hour,
        peak_count=active[peak_hour],
        quiet_hour=quiet_hour,
        quiet_count=active[quiet_hour],
        top_hours_share=sum(top) / total,
        total=total,
    )


def aggregate_co_peaks(
    rhythms: dict[str, HourlyRhythm],
) -> tuple[tuple[int, tuple[str, ...]], ...]:
    """Hours where two or more categories share their peak — the raw
    material for a cross-signal coincidence insight. Sorted by hour."""
    by_hour: dict[int, list[str]] = {}
    for cat, rh in rhythms.items():
        by_hour.setdefault(rh.peak_hour, []).append(cat)
    return tuple(
        (h, tuple(sorted(cats)))
        for h, cats in sorted(by_hour.items())
        if len(cats) >= 2
    )


def aggregate_hour_of_day(
    events: list[dict[str, Any]],
) -> dict[int, dict[str, int]]:
    """Return ``{hour: {event_type: count}}`` for all 24 hours."""
    out: dict[int, dict[str, int]] = {h: {} for h in range(24)}
    for ev in events:
        ts = _parsing._parse_ts(ev.get("ts", ""))
        if ts is None:
            continue
        hour = ts.hour
        typ = ev.get("type") or "unknown"
        bucket = out[hour]
        bucket[typ] = bucket.get(typ, 0) + 1
    return out


def aggregate_day_of_week_x_hour(
    events: list[dict[str, Any]],
) -> tuple[tuple[int, ...], ...]:
    """Return a 7×24 grid of total event counts."""
    grid: list[list[int]] = [[0] * 24 for _ in range(7)]
    for ev in events:
        ts = _parsing._parse_ts(ev.get("ts", ""))
        if ts is None:
            continue
        grid[ts.weekday()][ts.hour] += 1
    return tuple(tuple(row) for row in grid)


def aggregate_per_network(
    events: list[dict[str, Any]],
) -> tuple[NetworkAggregate, ...]:
    """Group events by associated BSSID via the connection_update walk."""
    acc = _PerNetworkAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"), _parsing._parse_ts(ev.get("ts", "")))
    return acc.finalize()


def aggregate_daily_trend(
    events: list[dict[str, Any]],
) -> tuple[DailyCount, ...]:
    """Per-day total counts + 7-day rolling average."""
    daily: dict[str, int] = {}
    for ev in events:
        ts = _parsing._parse_ts(ev.get("ts", ""))
        if ts is None:
            continue
        d = ts.date().isoformat()
        daily[d] = daily.get(d, 0) + 1
    return _finalize_daily_trend(daily)


def aggregate_top_contributors(
    events: list[dict[str, Any]],
    *,
    n: int = 10,
) -> TopContributors:
    """Three sub-rankings: BSSIDs (roam+stir), BLE (seen), LAN (dhcp_rotation)."""
    acc = _TopContributorsAcc()
    for ev in events:
        acc.feed(ev, ev.get("type"))
    return acc.finalize(n=n)


# ---------- single-pass top-level analyser ----------


def analyze(
    events: list[dict[str, Any]],
    *,
    source_path: str = "",
    source_paths: list[str] | None = None,
    since: timedelta | None = None,
) -> Report:
    """Turn a list of parsed events into a Report in a single event pass.

    Each event's ISO-8601 ``ts`` string is parsed at most once via
    ``_parse_ts()`` and shared across core stats, observability,
    cross-session aggregations, and heuristics.
    """
    counts: dict[str, int] = {}
    associations: list[tuple[str | None, str | None]] = []
    band_switches = 0
    inter_ap_roams = 0
    disassociates = 0

    stir_modes: dict[str, int] = {}
    stir_confidences: dict[str, int] = {}
    stir_locations: dict[str, int] = {}
    stir_sigmas: list[float] = []

    latency_by_target: dict[str, int] = {}
    latency_max_rtt: float | None = None

    loss_max_pct: float | None = None
    loss_count = 0
    router_loss_count = 0

    network_changes: list[tuple[str | None, str | None]] = []
    distinct_router_ips: set[str] = set()

    timestamps: list[datetime] = []

    scenes_observed: list[str] = []
    scene_sources_map: dict[str, str] = {}
    source_rank = {"cli": 4, "env": 3, "yaml": 2, "auto": 1, "default": 0}
    distinct_bssids: set[str] = set()
    distinct_ble_identifiers: set[str] = set()

    # Single-pass accumulators (observability + cross-session).
    coverage_acc = _CoverageAcc()
    conn_quality_acc = _ConnectionQualityAcc()
    neighbors_acc = _NeighborsAcc()

    hour_buckets_acc: dict[int, dict[str, int]] = {h: {} for h in range(24)}
    dxh_grid: list[list[int]] = [[0] * 24 for _ in range(7)]
    daily_acc: dict[str, int] = {}
    per_net_acc = _PerNetworkAcc()
    contributors_acc = _TopContributorsAcc()
    dwell_acc = _BleDwellAcc()
    population_acc = _BlePopulationAcc()

    last_date_tuple: tuple[int, int, int] | None = None
    last_day_key = ""

    for ev in events:
        raw_kind = ev.get("type")
        kind = raw_kind if isinstance(raw_kind, str) and raw_kind else "unknown"
        counts[kind] = counts.get(kind, 0) + 1
        ts = _parsing._parse_ts(ev.get("ts", ""))
        if ts is not None:
            timestamps.append(ts)
            h_bucket = hour_buckets_acc[ts.hour]
            h_bucket[kind] = h_bucket.get(kind, 0) + 1
            dxh_grid[ts.weekday()][ts.hour] += 1
            dtuple = (ts.year, ts.month, ts.day)
            if dtuple != last_date_tuple:
                last_date_tuple = dtuple
                last_day_key = f"{dtuple[0]:04d}-{dtuple[1]:02d}-{dtuple[2]:02d}"
            daily_acc[last_day_key] = daily_acc.get(last_day_key, 0) + 1

        if kind == "link_state":
            state = ev.get("state")
            if state == "associated":
                associations.append((_opt_str(ev.get("ssid")), _opt_str(ev.get("bssid"))))
            elif state == "disassociated":
                disassociates += 1
        elif kind == "roam":
            kind_field = ev.get("kind")
            if kind_field == "band_switch":
                band_switches += 1
            else:
                inter_ap_roams += 1
        elif kind == "rf_stir":
            mode = _str_or(ev.get("mode"), "unknown")
            stir_modes[mode] = stir_modes.get(mode, 0) + 1
            conf = _str_or(ev.get("confidence"), "unknown")
            stir_confidences[conf] = stir_confidences.get(conf, 0) + 1
            loc = _str_or(ev.get("location"), "unknown")
            stir_locations[loc] = stir_locations.get(loc, 0) + 1
            mag = _finite_num(ev.get("magnitude_db"))
            if mag is not None:
                stir_sigmas.append(mag)
        elif kind == "latency_spike":
            target = _str_or(ev.get("target"), "unknown")
            latency_by_target[target] = latency_by_target.get(target, 0) + 1
            rtt = _finite_num(ev.get("rtt_ms"))
            if rtt is not None:
                latency_max_rtt = (
                    rtt if latency_max_rtt is None
                    else max(latency_max_rtt, rtt)
                )
            ip = ev.get("target_ip")
            if isinstance(ip, str) and ev.get("target") == "router":
                distinct_router_ips.add(ip)
        elif kind == "loss_burst":
            loss_count += 1
            pct = _finite_num(ev.get("loss_pct"))
            if pct is not None:
                loss_max_pct = (
                    pct if loss_max_pct is None else max(loss_max_pct, pct)
                )
            target = ev.get("target")
            if target in ("router", None):
                router_loss_count += 1
                ip = ev.get("target_ip")
                if isinstance(ip, str):
                    distinct_router_ips.add(ip)
        elif kind == "network_change":
            network_changes.append((
                _opt_str(ev.get("previous_router_ip")),
                _opt_str(ev.get("new_router_ip")),
            ))
        elif kind == "session_meta":
            scene = ev.get("scene")
            if isinstance(scene, str) and scene:
                scenes_observed.append(scene)
                src = _str_or(ev.get("scene_source"), "default")
                if scene not in scene_sources_map or (
                    source_rank.get(src, 0)
                    > source_rank.get(scene_sources_map[scene], 0)
                ):
                    scene_sources_map[scene] = src

        bssid = ev.get("bssid")
        if isinstance(bssid, str) and bssid:
            distinct_bssids.add(bssid.lower())
        ble_id = ev.get("identifier")
        if isinstance(ble_id, str) and ble_id and kind in (
            "ble_device_seen", "ble_device_left",
        ):
            distinct_ble_identifiers.add(ble_id)

        # Feed observability & cross-session accumulators in the same pass.
        coverage_acc.feed(ev, kind)
        conn_quality_acc.feed(ev, kind)
        neighbors_acc.feed(ev, kind)
        per_net_acc.feed(ev, kind, ts)
        dwell_acc.feed(ev, kind)

        if kind == "ble_device_seen":
            stable_key = _parsing._ble_stable_key(ev)
            contributors_acc.feed(
                ev, kind, stable_key=stable_key, key_computed=True,
            )
            population_acc.feed(
                ev, kind, ts, stable_key=stable_key, key_computed=True,
            )
        else:
            contributors_acc.feed(ev, kind)
            if kind == "ble_device_left":
                population_acc.feed(ev, kind, ts)

    paths_t = tuple(source_paths) if source_paths else (
        (source_path,) if source_path else ()
    )
    span_start = min(timestamps) if timestamps else None
    span_end = max(timestamps) if timestamps else None
    span = (
        (span_end - span_start)
        if (span_start is not None and span_end is not None)
        else timedelta(0)
    )
    enable_cross_session = (
        (len(paths_t) > 1) or (since is not None) or (span >= _LONG_SPAN)
    )
    if enable_cross_session:
        hour_buckets = hour_buckets_acc
        dxh = tuple(tuple(row) for row in dxh_grid)
        per_net = per_net_acc.finalize()
        daily = _finalize_daily_trend(daily_acc)
        contributors = contributors_acc.finalize()
        dwell = dwell_acc.finalize()
        population = population_acc.finalize()
        rhythms = {
            cat: rh
            for cat in ("ble_device_seen", "rf_stir", "loss_burst",
                        "latency_spike", "roam")
            if (rh := aggregate_hourly_rhythm(hour_buckets, cat)) is not None
        }
        co_peaks = aggregate_co_peaks(rhythms)
    else:
        hour_buckets = {}
        dxh = ()
        per_net = ()
        daily = ()
        contributors = None
        dwell = None
        population = None
        rhythms = {}
        co_peaks = ()

    report = Report(
        path=source_path or (paths_t[0] if paths_t else ""),
        span_start=span_start,
        span_end=span_end,
        total_events=len(events),
        counts_by_type=counts,
        associations=associations,
        roams=band_switches + inter_ap_roams,
        band_switches=band_switches,
        inter_ap_roams=inter_ap_roams,
        disassociates=disassociates,
        stir_count=counts.get("rf_stir", 0),
        stir_modes=stir_modes,
        stir_confidences=stir_confidences,
        stir_locations=stir_locations,
        stir_sigma_min=min(stir_sigmas) if stir_sigmas else None,
        stir_sigma_max=max(stir_sigmas) if stir_sigmas else None,
        stir_sigma_p50=(
            statistics.median(stir_sigmas) if stir_sigmas else None
        ),
        latency_spike_count=counts.get("latency_spike", 0),
        latency_spike_by_target=latency_by_target,
        latency_spike_max_rtt=latency_max_rtt,
        loss_burst_count=loss_count,
        loss_burst_max_pct=loss_max_pct,
        router_loss_burst_count=router_loss_count,
        network_changes=network_changes,
        distinct_router_ips=tuple(sorted(distinct_router_ips)),
        source_paths=paths_t,
        since=since,
        hour_of_day=hour_buckets,
        day_of_week_x_hour=dxh,
        per_network=per_net,
        daily_trend=daily,
        top_contributors=contributors,
        scenes=tuple(scenes_observed),
        scene_sources=scene_sources_map,
        observed_bssid_count=len(distinct_bssids),
        observed_ble_identifier_count=len(distinct_ble_identifiers),
        ble_dwell=dwell,
        ble_population=population,
        hourly_rhythms=rhythms,
        co_peaks=co_peaks,
        coverage=coverage_acc.finalize(),
        connection_quality=conn_quality_acc.finalize(),
        neighbors=neighbors_acc.finalize(),
    )

    insights = list(
        _run_heuristics(report, events, parsed_timestamps=timestamps)
    )
    return replace(report, insights=insights)
