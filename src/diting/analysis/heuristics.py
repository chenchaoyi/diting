"""Rule-based diagnostic and temporal heuristics for analyzed reports."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Any

from ..i18n import t
from . import parsing as _parsing
from .models import (
    _CONCENTRATION_HOURS,
    _EXPECTED_QUIET_HOURS,
    _OFF_HOURS_IGNORED_TYPES,
    Insight,
    Report,
)

# ---------- heuristics ----------

def _run_heuristics(
    r: Report,
    events: list[dict[str, Any]],
    *,
    parsed_timestamps: list[datetime] | None = None,
) -> list[Insight]:
    """Generate a list of insights from the aggregated report.

    Each heuristic is small and self-contained so adding new
    rules later is a one-function change. Order matters only
    for presentation — the renderer prints them in declared
    order, so put the most important / most actionable rules
    early.
    """
    out: list[Insight] = []

    # -- 1. Empty file: no events at all
    if r.total_events == 0:
        out.append(Insight(
            severity="warn",
            title=t("Empty log"),
            detail=t(
                "No JSONL events parsed. Is diting still writing? "
                "Check the path and that the producer is running."
            ),
            todo=t("Re-run with --log on a session that produces events."),
        ))
        return out

    # -- 2. Mixed-timezone heuristic (the timestamp bug we just fixed)
    #     If two consecutive timestamps differ by an integer number
    #     of hours within a few seconds, the producer probably mixed
    #     local + UTC labelling. Surface as a warning since the
    #     analysis below treats timestamps at face value.
    if parsed_timestamps is not None:
        # Fast path: avoid O(N log N) sort when timestamps are already ordered.
        is_sorted = all(
            parsed_timestamps[i] >= parsed_timestamps[i - 1]
            for i in range(1, len(parsed_timestamps))
        )
        sorted_ts = parsed_timestamps if is_sorted else sorted(parsed_timestamps)
    else:
        sorted_ts = sorted(
            ts for ts in (
                _parsing._parse_ts(ev.get("ts", "")) for ev in events
            ) if ts is not None
        )
    suspicious_jump = False
    for i in range(1, len(sorted_ts)):
        gap = (sorted_ts[i] - sorted_ts[i - 1]).total_seconds()
        # Specifically: gap is N hours (1..23) within 5 s (likely local/UTC tz mislabel).
        if 3595.0 < gap < 82805.0 and abs(gap - round(gap / 3600.0) * 3600.0) < 5.0:
            suspicious_jump = True
            break
    if suspicious_jump:
        out.append(Insight(
            severity="warn",
            title=t("Timezone mismatch in log"),
            detail=t(
                "Adjacent events span an exact-hour gap, which usually "
                "means producer wrote some timestamps as local time "
                "labelled UTC. Versions before the timestamp fix had "
                "this bug."
            ),
            todo=t(
                "Update diting and re-record. Existing data is still "
                "usable but cross-timezone analysis may misorder events."
            ),
        ))

    # -- 3. Single-AP environment monitoring
    high_conf = r.stir_confidences.get("high", 0)
    if r.stir_count >= 5 and high_conf == 0 and len(r.stir_locations) <= 1:
        out.append(Insight(
            severity="note",
            title=t("All stir events medium-confidence"),
            detail=t(
                "Every RF stir landed at medium confidence and on one "
                "AP location ({n} events). With only one co-located AP "
                "diting cannot upgrade events to high confidence — "
                "redundancy fusion needs ≥2 APs in the same room.",
                n=r.stir_count,
            ),
            todo=t(
                "If you want richer presence detection, add a second "
                "AP in the same area on a different channel. Keep your "
                "existing per-floor layout for coverage; add a near "
                "duplicate only where you want the disambiguation."
            ),
        ))

    # -- 4. Sustained stir cluster (continuous activity)
    if r.stir_count >= 3 and r.stir_sigma_p50 is not None and r.stir_sigma_p50 >= 3.0:
        out.append(Insight(
            severity="info",
            title=t("Sustained RF activity"),
            detail=t(
                "{n} stir events with median σ {sigma} dB (range "
                "{lo}–{hi}). Long runs at a similar σ suggest "
                "ongoing motion rather than isolated spikes.",
                n=r.stir_count,
                sigma=f"{r.stir_sigma_p50:.1f}",
                lo=f"{r.stir_sigma_min:.1f}" if r.stir_sigma_min else "?",
                hi=f"{r.stir_sigma_max:.1f}" if r.stir_sigma_max else "?",
            ),
        ))

    # -- 5. Latency spikes with no loss
    if r.latency_spike_count >= 1 and r.loss_burst_count == 0:
        out.append(Insight(
            severity="note",
            title=t("Latency spikes without loss"),
            detail=t(
                "{n} latency spikes fired with zero loss bursts. "
                "Single RTT spikes (router/CPU busy, transient queue, "
                "scan overlap) are different from sustained packet "
                "loss; this set looks like jitter, not link failure.",
                n=r.latency_spike_count,
            ),
            todo=t(
                "If spikes correlate with stir bursts, the AP may be "
                "doing background scans during high airtime. Disable "
                "auto-channel or lower BLE scan rate on the AP if "
                "available."
            ),
        ))

    # -- 6. Loss bursts present
    if r.loss_burst_count >= 1:
        scaled = _scaled_loss_pct(r)
        out.append(Insight(
            severity="warn",
            title=t("Real packet loss observed"),
            detail=t(
                "{n} loss-burst events (peak {pct}%). This is sustained "
                "loss, not single-packet jitter — investigate before "
                "assuming a transient.",
                n=r.loss_burst_count,
                pct=f"{scaled:.0f}" if scaled is not None else "?",
            ),
            todo=t(
                "Check the gateway probe target separately from WAN. "
                "Gateway loss → LAN issue (cable, AP overload). WAN "
                "loss only → ISP / upstream issue."
            ),
        ))

    # -- 6b. Network change observed
    if r.network_changes:
        moves = ", ".join(
            f"{prev or '?'} → {new or '?'}"
            for prev, new in r.network_changes
        )
        out.append(Insight(
            severity="info",
            title=t("Network change(s) detected"),
            detail=t(
                "{n} gateway-IP transition(s) during this session: "
                "{moves}. Treat per-network statistics separately — "
                "stir / latency / loss aggregates pre and post a "
                "network change describe physically different APs.",
                n=len(r.network_changes), moves=moves,
            ),
        ))

    # -- 6c. Stale latency target after roam (the user's bug)
    #     Pre-fix bug: LatencyPoller did not refresh on router_ip
    #     change, so it kept pinging the previous network's
    #     gateway. The smoking gun in the log is "all loss_burst
    #     events target the same router IP" combined with "no
    #     network_change events" combined with "gateway IPs
    #     across roam events are inconsistent". When we DO have
    #     network_change events the heuristic stays quiet — that
    #     means the post-fix code refreshed the poller correctly.
    if (
        r.router_loss_burst_count >= 5
        and not r.network_changes
        and len(r.distinct_router_ips) <= 1
        and r.roams >= 1
    ):
        ip = r.distinct_router_ips[0] if r.distinct_router_ips else "?"
        out.append(Insight(
            severity="warn",
            title=t("Loss bursts may be probing a stale gateway"),
            detail=t(
                "All {n} loss-burst events target {ip}, even though "
                "the session crossed {roams} roam(s). Pre-0.7.0 "
                "versions had a bug where LatencyPoller did not "
                "refresh after a network change, so the probe kept "
                "pinging the previous network's gateway. The flood "
                "of loss bursts is then a measurement artifact, not "
                "real link degradation.",
                n=r.router_loss_burst_count, ip=ip, roams=r.roams,
            ),
            todo=t(
                "Update diting and re-record. Post-fix the "
                "LatencyPoller rebuilds on every gateway-IP change "
                "and emits an explicit network_change event."
            ),
        ))

    # -- 7. Frequent disassociates (sticky AP / weak signal cycling)
    if r.disassociates >= 3:
        out.append(Insight(
            severity="warn",
            title=t("Repeated disassociations"),
            detail=t(
                "{n} disassociate events. Repeated reconnects within "
                "one session usually mean weak signal at the edge of "
                "an AP's range, mixed PHY/MCS issues, or driver hand-"
                "off problems.",
                n=r.disassociates,
            ),
            todo=t(
                "Look at your roam events to see if the Mac is failing "
                "to find a target, then either move the second AP "
                "closer or enable 802.11k/v on the existing one."
            ),
        ))

    # -- 8. Roam-heavy session (potential sticky AP)
    if r.roams >= 5:
        ratio = r.band_switches / max(1, r.roams)
        if ratio > 0.7:
            out.append(Insight(
                severity="info",
                title=t("Mostly band-switch roams"),
                detail=t(
                    "{n} roams of which {pct}% were band switches "
                    "(2.4 ↔ 5 GHz on the same AP). Common sign of an "
                    "AP doing aggressive band-steering; no action "
                    "needed unless the Mac picks 2.4 too often.",
                    n=r.roams,
                    pct=int(ratio * 100),
                ),
            ))
        else:
            out.append(Insight(
                severity="note",
                title=t("Frequent inter-AP roams"),
                detail=t(
                    "{n} roams, mostly across different APs. Either you "
                    "are walking around the building, or APs nearby "
                    "have similar enough RSSI that the Mac keeps "
                    "switching between them.",
                    n=r.roams,
                ),
                todo=t(
                    "If you weren't moving, check whether two APs "
                    "advertise the same SSID with overlapping coverage "
                    "and similar TX power. Consider lowering one or "
                    "splitting SSIDs."
                ),
            ))

    # -- T (temporal / population, enrich-temporal-analysis). These only
    #    have inputs on a long-timeline run (the aggregates are None /
    #    empty otherwise), so each guards on its own aggregate.
    out.extend(_temporal_heuristics(r))

    # -- 9. Short session warning
    if (
        r.span_start is not None and r.span_end is not None
        and (r.span_end - r.span_start) < timedelta(minutes=10)
    ):
        out.append(Insight(
            severity="info",
            title=t("Short observation window"),
            detail=t(
                "Log spans under 10 minutes. Heuristics that need "
                "trends (RSSI baselines, traffic patterns) will be "
                "noisy on this little data."
            ),
            todo=t(
                "Re-run with --log over a longer session "
                "(an evening, a workday) for richer signal."
            ),
        ))

    return out


def _category_label(category: str) -> str:
    """Short human label for an event category in temporal copy."""
    return {
        "ble_device_seen": t("BLE arrivals"),
        "rf_stir": t("RF stir"),
        "loss_burst": t("packet loss"),
        "latency_spike": t("latency spikes"),
        "roam": t("roams"),
    }.get(category, category)


def _hour_band(hours: range) -> str:
    """`range(0, 6)` → `00:00–06:00`."""
    return f"{hours.start:02d}:00–{hours.stop:02d}:00"


def _temporal_heuristics(r: "Report") -> list[Insight]:
    """Temporal / population / coincidence insights for a long-timeline
    run. Each guards on its own aggregate, so a short log (aggregates
    None / empty) yields nothing."""
    out: list[Insight] = []

    # -- T1. BLE arrival rhythm
    rh = r.hourly_rhythms.get("ble_device_seen")
    if rh is not None and rh.total >= 50:
        if rh.concentrated:
            shape = t(
                "The busiest {n} hours hold {pct}% of arrivals — a "
                "concentrated daily cycle (people arriving / leaving), "
                "not a flat background.",
                n=_CONCENTRATION_HOURS, pct=int(rh.top_hours_share * 100),
            )
        else:
            shape = t(
                "Arrivals are spread fairly evenly across the day — a "
                "steady ambient churn rather than a clear arrival cycle."
            )
        out.append(Insight(
            severity="info",
            title=t("BLE arrival rhythm"),
            detail=t(
                "BLE arrivals peak around {peak}:00 ({pk}/h) and bottom "
                "out around {quiet}:00 ({qt}/h). {shape}",
                peak=rh.peak_hour, pk=rh.peak_count,
                quiet=rh.quiet_hour, qt=rh.quiet_count, shape=shape,
            ),
            todo=t(
                "Treat the peak hours as your occupancy window; capture "
                "during one to see what is actually arriving."
            ),
        ))

    # -- T2. Dwell / foot-traffic read
    dw = r.ble_dwell
    if dw is not None and dw.n >= 30:
        frac = dw.transient / dw.n
        if frac >= 0.5:
            read = t(
                "{pct}% of sightings were brief — high transient "
                "foot-traffic (devices passing through), not a stable "
                "resident population.",
                pct=int(frac * 100),
            )
        else:
            read = t(
                "Most devices lingered — a stable resident population "
                "rather than pass-through traffic."
            )
        out.append(Insight(
            severity="info",
            title=t("BLE dwell — foot-traffic vs residents"),
            detail=t(
                "{n} departures: median dwell {p50}, 90th-pct {p90}. "
                "{trans} brief (<2 min), {ling} lingering, {res} "
                "resident (>30 min). {read}",
                n=dw.n, p50=_format_duration(dw.p50_s),
                p90=_format_duration(dw.p90_s), trans=dw.transient,
                ling=dw.lingering, res=dw.resident, read=read,
            ),
        ))

    # -- T3. Population — fixtures vs pass-bys
    pop = r.ble_population
    if pop is not None and pop.distinct_devices >= 5:
        unk = (
            t(
                " {u} sightings had no stable identity and are excluded "
                "from the count.",
                u=pop.unkeyable_sightings,
            )
            if pop.unkeyable_sightings else ""
        )
        out.append(Insight(
            severity="info",
            title=t("Device population"),
            detail=t(
                "{n} distinct physical devices over the log (counted by "
                "stable identity, not the rotating BLE address). {res} "
                "were present across most of the span (fixtures / "
                "regulars); {passers} appeared in a single hour "
                "(pass-bys).{unk}",
                n=pop.distinct_devices, res=pop.residents,
                passers=pop.passersby, unk=unk,
            ),
        ))

    # -- T4. Off-hours activity (scene-aware)
    scene = r.scenes[0] if len(set(r.scenes)) == 1 else None
    quiet_hours = _EXPECTED_QUIET_HOURS.get(scene) if scene else None
    if quiet_hours is not None and r.hour_of_day:
        def _non_heartbeat(bucket: dict[str, int]) -> int:
            return sum(
                n for typ, n in bucket.items()
                if typ not in _OFF_HOURS_IGNORED_TYPES
            )

        total = sum(_non_heartbeat(b) for b in r.hour_of_day.values())
        quiet_total = sum(
            _non_heartbeat(b)
            for h, b in r.hour_of_day.items() if h in quiet_hours
        )
        share = (quiet_total / total) if total else 0.0
        if share >= 0.15:
            out.append(Insight(
                severity="note",
                title=t("Activity during expected-quiet hours"),
                detail=t(
                    "{pct}% of all events fell in the `{scene}` scene's "
                    "expected-quiet window ({band}). Off-baseline timing "
                    "is more noteworthy than the same activity in-hours.",
                    pct=int(share * 100), scene=scene,
                    band=_hour_band(quiet_hours),
                ),
                todo=t(
                    "Skim the overnight events: a device that is active "
                    "when the space should be empty is worth identifying."
                ),
            ))

    # -- T5. Cross-signal coincidence — a rare signal concentrating in the
    #    busy arrival hours is a hypothesis worth a targeted re-capture.
    ble_rh = r.hourly_rhythms.get("ble_device_seen")
    if ble_rh is not None and r.hour_of_day:
        ble_counts = {
            h: r.hour_of_day.get(h, {}).get("ble_device_seen", 0)
            for h in range(24)
        }
        active = [n for n in ble_counts.values() if n > 0]
        median = statistics.median(active) if active else 0
        busy = {h for h, n in ble_counts.items() if n > median}
        for cat in ("loss_burst", "latency_spike", "rf_stir"):
            crh = r.hourly_rhythms.get(cat)
            if crh is None or crh.total < 3:
                continue
            in_busy = sum(
                r.hour_of_day.get(h, {}).get(cat, 0) for h in busy
            )
            if in_busy / crh.total < 0.6:
                continue
            hours = sorted(
                h for h in range(24)
                if r.hour_of_day.get(h, {}).get(cat, 0) > 0 and h in busy
            )
            hours_str = ", ".join(f"{h:02d}:00" for h in hours)
            out.append(Insight(
                severity="note",
                title=t("Signals coinciding in time"),
                detail=t(
                    "{label} concentrated in the busy BLE-arrival hours "
                    "({hours}) — {frac}% of it fell when arrivals were "
                    "above the daily median. A shared timing is a "
                    "hypothesis, not a cause: e.g. loss / latency rising "
                    "as devices arrive points to airtime contention "
                    "during the busy window.",
                    label=_category_label(cat), hours=hours_str,
                    frac=int(in_busy / crh.total * 100),
                ),
                todo=t(
                    "Capture with --log during {hours} and re-analyze to "
                    "test whether the signals are actually linked.",
                    hours=hours_str,
                ),
            ))

    return out


# ---------- rendering ----------

def _format_duration(seconds: float) -> str:
    """Pick the right unit for a duration so a 1-second span does
    not read as '1 min'. Three shapes: seconds-only when under a
    minute, minutes when under an hour, hours+minutes beyond.
    """
    secs = int(seconds)
    if secs < 60:
        return t("{n}s", n=secs)
    minutes = secs // 60
    if minutes < 60:
        return t("{n} min", n=minutes)
    hours = minutes // 60
    rem = minutes % 60
    return t("{h}h {m}m", h=hours, m=rem)


def _scaled_loss_pct(report: Report) -> float | None:
    """Best-effort percent value (0..100) for the report's max
    loss_burst.

    Logs produced before the aggregate-window fix (where the
    rolling-window cutoff was a no-op for samples that had been
    in history > window seconds) carried loss_pct as a
    fraction-of-session 0..1 instead of the documented 0..100.
    Detect that shape via "max < 1.0 AND we have any loss
    bursts" and re-scale so the rendered "peak X%" is honest.
    Newer logs (post-fix) already carry 0..100 percentages and
    pass through unchanged.
    """
    pct = report.loss_burst_max_pct
    if pct is None or report.loss_burst_count == 0:
        return None
    if 0 < pct < 1.0:
        return pct * 100.0
    return pct

