"""7x24 historical network stability, fault attribution, jitter time-of-day
clustering, and newcomer/unfamiliar device dwell report (`diting report`).

Synthesizes persistent on-disk sentinel data collected by `diting daemon`
(and TUI/stream sessions):
  1. `OutageStore` (`diting-outages.jsonl`) — sustained `wan`, `router`, `wifi`
     outages and interval-merged uptime %.
  2. Daily / rolling JSONL telemetry logs (`~/.diting/logs/*.jsonl`) —
     `latency_spike`, `loss_burst`, `roam`, and `rf_stir` timestamps.
  3. `FamiliarityStore` (`diting-familiarity.json`) — newly arrived LAN/BLE
     entities and unconfirmed devices ranked by multi-day recurrence and dwell.
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from .familiarity import default_store_path as default_familiarity_path
from .i18n import t
from .oui import load_ouis_layered, lookup_oui_vendor
from .outage_log import OutageRecord, OutageStore, summarize_outages

_SPARK_BARS = "▁▂▃▄▅▆▇█"
_MAX_LOG_TAIL_BYTES = 2 * 1024 * 1024  # cap per-file scan to 2 MiB for <20ms speed


def _score_to_grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    return "D"


def _scores_to_sparkline(scores: list[int]) -> str:
    if not scores:
        return ""
    chars: list[str] = []
    for s in scores:
        clamped = max(0, min(100, int(s)))
        idx = min(len(_SPARK_BARS) - 1, int(round((clamped / 100.0) * (len(_SPARK_BARS) - 1))))
        chars.append(_SPARK_BARS[idx])
    return "".join(chars)


def _default_logs_dirs() -> list[Path]:
    state_raw = os.environ.get("DITING_STATE_DIR", "").strip()
    state_base = (
        Path(state_raw).expanduser()
        if state_raw
        else Path.home() / ".diting"
    )
    logs_dir = state_base / "logs"
    return [logs_dir] if logs_dir.is_dir() else []


def _read_recent_log_events(
    logs_dirs: list[Path],
    *,
    cutoff_utc: datetime,
    ref_utc: datetime,
    target_tz: tzinfo | None = None,
) -> list[dict[str, Any]]:
    cutoff_epoch = cutoff_utc.timestamp()
    candidates: list[Path] = []
    seen_paths: set[Path] = set()
    for d in logs_dirs:
        if not d.is_dir():
            continue
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for p in entries:
            if not p.is_file():
                continue
            name = p.name
            if not (name.endswith(".jsonl") or ".jsonl." in name):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_mtime < (cutoff_epoch - 3600):
                continue
            resolved = p.resolve()
            if resolved not in seen_paths:
                seen_paths.add(resolved)
                candidates.append(p)

    events: list[dict[str, Any]] = []
    wanted_types = {"latency_spike", "loss_burst", "roam", "rf_stir"}
    for p in candidates:
        try:
            size = p.stat().st_size
            with p.open("rb") as fh:
                if size > _MAX_LOG_TAIL_BYTES:
                    fh.seek(size - _MAX_LOG_TAIL_BYTES, os.SEEK_SET)
                    raw = fh.read()
                    nl = raw.find(b"\n")
                    raw = raw[nl + 1 :] if nl >= 0 else b""
                else:
                    raw = fh.read()
            text = raw.decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if not line or '"type"' not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            ev_type = obj.get("type")
            if ev_type not in wanted_types:
                continue
            ts_raw = obj.get("ts")
            if not isinstance(ts_raw, str):
                continue
            try:
                dt = datetime.fromisoformat(ts_raw)
                dt_utc = (
                    dt.replace(tzinfo=timezone.utc)
                    if dt.tzinfo is None
                    else dt.astimezone(timezone.utc)
                )
            except ValueError:
                continue
            if cutoff_utc <= dt_utc <= ref_utc:
                obj["_dt_local"] = (
                    dt_utc.astimezone(target_tz)
                    if target_tz is not None
                    else dt.astimezone()
                )
                events.append(obj)
    return events


def _compute_score(
    *,
    window_s: float,
    total_downtime_s: float,
    wan_count: int,
    router_count: int,
    wifi_count: int,
    spike_count: int,
    burst_count: int,
) -> int:
    downtime_ratio = min(1.0, max(0.0, total_downtime_s / max(1.0, window_s)))
    # 1% downtime -> -15 pts; >= 3% downtime -> -45 pts cap.
    downtime_penalty = min(45.0, downtime_ratio * 1500.0)
    outage_penalty = min(
        30.0,
        (wan_count * 3.0) + (router_count * 3.0) + (wifi_count * 2.0),
    )
    spike_penalty = min(15.0, spike_count * 0.5)
    burst_penalty = min(10.0, burst_count * 1.5)
    raw = 100.0 - downtime_penalty - outage_penalty - spike_penalty - burst_penalty
    return max(0, min(100, int(round(raw))))


def _detect_peak_issue_window(hour_weights: list[float]) -> str | None:
    """Identify a recurring 2-hour local time window if problem weight clusters."""
    if len(hour_weights) != 24:
        return None
    total = sum(hour_weights)
    if total < 3.0:
        return None
    best_h = 0
    best_w = -1.0
    for h in range(24):
        w = hour_weights[h] + hour_weights[(h + 1) % 24]
        if w > best_w:
            best_w = w
            best_h = h
    if best_w < 3.0 or (best_w / total) < 0.35:
        return None
    end_h = (best_h + 2) % 24
    return f"{best_h:02d}:00-{end_h:02d}:00"


def _analyze_familiarity_devices(
    path: Path,
    *,
    cutoff_local: datetime,
    ref_local: datetime,
) -> dict[str, Any]:
    empty = {
        "new_lan_count": 0,
        "new_ble_count": 0,
        "active_lan_count": 0,
        "unconfirmed_lan_count": 0,
        "top_unconfirmed": [],
    }
    if not path.is_file():
        return empty
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    records = doc.get("records") if isinstance(doc, dict) else None
    if not isinstance(records, dict):
        return empty

    cutoff_day = cutoff_local.date().isoformat()
    ref_day = ref_local.date().isoformat()
    ma_l, ma_m, ma_s = load_ouis_layered()
    new_lan = 0
    new_ble = 0
    active_lan = 0
    unconfirmed_lan = 0
    candidates: list[tuple[tuple[int, float, int], dict[str, Any]]] = []

    for key, raw in records.items():
        if not isinstance(key, str) or not isinstance(raw, dict):
            continue
        if key.startswith("alert:") or key.startswith("ble:vg:"):
            continue
        kind = str(raw.get("kind") or "")
        if kind not in ("lan", "ble"):
            continue
        first_str = raw.get("first_seen_ever")
        last_str = raw.get("last_seen")
        if not isinstance(last_str, str):
            continue
        try:
            last_parsed = datetime.fromisoformat(last_str)
            last_dt = (
                last_parsed.replace(tzinfo=cutoff_local.tzinfo)
                if last_parsed.tzinfo is None
                else last_parsed.astimezone(cutoff_local.tzinfo)
            )
        except ValueError:
            continue
        if last_dt < cutoff_local:
            continue

        is_new = False
        if isinstance(first_str, str):
            try:
                first_parsed = datetime.fromisoformat(first_str)
                first_dt = (
                    first_parsed.replace(tzinfo=cutoff_local.tzinfo)
                    if first_parsed.tzinfo is None
                    else first_parsed.astimezone(cutoff_local.tzinfo)
                )
                is_new = first_dt >= cutoff_local
            except ValueError:
                is_new = False

        if kind == "lan":
            active_lan += 1
            if is_new:
                new_lan += 1
        elif kind == "ble" and is_new:
            new_ble += 1

        trust_state = raw.get("trust_state")
        trusted = bool(raw.get("trusted", False)) or trust_state == "confirmed"
        if kind == "lan" and not trusted:
            unconfirmed_lan += 1

        if trusted:
            continue
        # Only rank LAN hosts or suspicious/multi-day BLE entities in dwell list.
        raw_days = raw.get("days")
        days_in_win = (
            sorted(
                d for d in raw_days
                if isinstance(d, str) and cutoff_day <= d <= ref_day
            )
            if isinstance(raw_days, list)
            else []
        )
        days_seen = max(1, len(days_in_win))
        if kind == "ble" and days_seen < 2 and trust_state != "suspicious":
            continue

        raw_dwell = raw.get("dwell_ewma_s")
        dwell_s = (
            round(float(raw_dwell), 1)
            if isinstance(raw_dwell, (int, float))
            and not isinstance(raw_dwell, bool)
            and math.isfinite(float(raw_dwell))
            and float(raw_dwell) >= 0
            else 0.0
        )
        sightings = int(raw.get("total_sightings") or 0)
        alias = (
            raw.get("alias").strip()
            if isinstance(raw.get("alias"), str) and raw.get("alias").strip()
            else None
        )
        ident = key.split(":", 1)[1] if ":" in key else key
        vendor: str | None = None
        display_id = ident
        if kind == "lan":
            vendor = lookup_oui_vendor(ident, ma_l=ma_l, ma_m=ma_m, ma_s=ma_s)
            display_id = ident
        else:
            if len(ident) > 18:
                display_id = ident[:16] + "…"

        entry: dict[str, Any] = {
            "kind": kind,
            "id": display_id,
            "trust_state": (
                trust_state
                if trust_state in ("unconfirmed", "suspicious")
                else "unconfirmed"
            ),
            "days_seen": days_seen,
            "dwell_ewma_s": dwell_s,
            "total_sightings": sightings,
            "is_new": is_new,
            "last_seen": last_str,
        }
        if alias:
            entry["alias"] = alias
        if vendor:
            entry["vendor"] = vendor
        if isinstance(first_str, str):
            entry["first_seen_ever"] = first_str
        rank_key = (
            1 if entry["trust_state"] == "suspicious" else 0,
            1 if kind == "lan" else 0,
            days_seen,
            dwell_s,
            sightings,
        )
        candidates.append((rank_key, entry))

    candidates.sort(key=lambda item: item[0], reverse=True)
    return {
        "new_lan_count": new_lan,
        "new_ble_count": new_ble,
        "active_lan_count": active_lan,
        "unconfirmed_lan_count": unconfirmed_lan,
        "top_unconfirmed": [item[1] for item in candidates[:5]],
    }


def build_weekly_report(
    *,
    days: float = 7.0,
    now: datetime | None = None,
    outage_store: OutageStore | None = None,
    familiarity_path: Path | None = None,
    logs_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Build a structured 7x24 network stability & unfamiliar device report."""
    if now is None:
        ref_local = datetime.now().astimezone()
    elif now.tzinfo is None:
        ref_local = now.astimezone()
    else:
        ref_local = now
    target_tz = ref_local.tzinfo
    ref_utc = ref_local.astimezone(timezone.utc)
    clean_days = max(0.01, float(days))
    window_s = clean_days * 86400.0
    cutoff_utc = ref_utc - timedelta(seconds=window_s)
    cutoff_local = cutoff_utc.astimezone(target_tz)

    store = outage_store if outage_store is not None else OutageStore()
    outages: list[OutageRecord] = store.read_recent(days=clean_days, now=ref_utc)
    overall = summarize_outages(outages, days=clean_days, now=ref_utc)

    by_target: dict[str, list[OutageRecord]] = {"wan": [], "router": [], "wifi": []}
    for rec in outages:
        bucket = rec.target if rec.target in by_target else "wan"
        by_target[bucket].append(rec)

    attribution: dict[str, dict[str, Any]] = {}
    for target in ("wan", "router", "wifi"):
        sub = summarize_outages(by_target[target], days=clean_days, now=ref_utc)
        attribution[target] = {
            "count": sub["count"],
            "downtime_s": sub["total_downtime_s"],
        }

    resolved_logs = logs_dirs if logs_dirs is not None else _default_logs_dirs()
    log_events = _read_recent_log_events(
        resolved_logs,
        cutoff_utc=cutoff_utc,
        ref_utc=ref_utc,
        target_tz=target_tz,
    )

    spike_count = 0
    burst_count = 0
    roam_count = 0
    rf_stir_count = 0
    hour_weights = [0.0] * 24
    spikes_by_day: dict[str, int] = {}
    bursts_by_day: dict[str, int] = {}

    for ev in log_events:
        ev_type = ev.get("type")
        dt_local: datetime = ev["_dt_local"]
        day_key = dt_local.date().isoformat()
        h = dt_local.hour
        if ev_type == "latency_spike":
            spike_count += 1
            spikes_by_day[day_key] = spikes_by_day.get(day_key, 0) + 1
            hour_weights[h] += 1.0
        elif ev_type == "loss_burst":
            burst_count += 1
            bursts_by_day[day_key] = bursts_by_day.get(day_key, 0) + 1
            hour_weights[h] += 2.5
        elif ev_type == "roam":
            roam_count += 1
        elif ev_type == "rf_stir":
            rf_stir_count += 1

    for rec in outages:
        try:
            st_local = datetime.fromisoformat(rec.started_at).astimezone(ref_local.tzinfo)
            hour_weights[st_local.hour] += max(2.0, min(12.0, rec.duration_s / 10.0))
        except ValueError:
            pass

    # Build up to 7 trailing calendar-day buckets (oldest -> newest).
    num_buckets = max(1, min(14, int(math.ceil(clean_days))))
    start_date = ref_local.date() - timedelta(days=num_buckets - 1)
    outages_by_day: dict[str, list[OutageRecord]] = {}
    for rec in outages:
        try:
            d_iso = datetime.fromisoformat(rec.started_at).astimezone(ref_local.tzinfo).date().isoformat()
            outages_by_day.setdefault(d_iso, []).append(rec)
        except ValueError:
            continue

    daily_buckets: list[dict[str, Any]] = []
    for offset in range(num_buckets):
        d = start_date + timedelta(days=offset)
        d_iso = d.isoformat()
        day_recs = outages_by_day.get(d_iso, [])
        day_end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=ref_local.tzinfo)
        if day_end > ref_local:
            day_end = ref_local
        day_sum = summarize_outages(day_recs, days=1.0, now=day_end)
        d_wan = sum(1 for r in day_recs if r.target == "wan")
        d_rtr = sum(1 for r in day_recs if r.target == "router")
        d_wifi = sum(1 for r in day_recs if r.target == "wifi")
        d_spikes = spikes_by_day.get(d_iso, 0)
        d_bursts = bursts_by_day.get(d_iso, 0)
        d_score = _compute_score(
            window_s=86400.0,
            total_downtime_s=day_sum["total_downtime_s"],
            wan_count=d_wan,
            router_count=d_rtr,
            wifi_count=d_wifi,
            spike_count=d_spikes,
            burst_count=d_bursts,
        )
        daily_buckets.append({
            "date": d_iso,
            "score": d_score,
            "outages": len(day_recs),
            "downtime_s": day_sum["total_downtime_s"],
            "spikes": d_spikes,
        })

    score = _compute_score(
        window_s=window_s,
        total_downtime_s=overall["total_downtime_s"],
        wan_count=attribution["wan"]["count"],
        router_count=attribution["router"]["count"],
        wifi_count=attribution["wifi"]["count"],
        spike_count=spike_count,
        burst_count=burst_count,
    )
    grade = _score_to_grade(score)
    daily_scores = [int(b["score"]) for b in daily_buckets]
    sparkline = _scores_to_sparkline(daily_scores)
    peak_window = _detect_peak_issue_window(hour_weights)

    fam_file = familiarity_path if familiarity_path is not None else default_familiarity_path()
    devices = _analyze_familiarity_devices(
        fam_file,
        cutoff_local=cutoff_local,
        ref_local=ref_local,
    )

    dominant_fault: str = "none"
    ranked_faults = sorted(
        ("wan", "router", "wifi"),
        key=lambda k: (attribution[k]["downtime_s"], attribution[k]["count"]),
        reverse=True,
    )
    if ranked_faults and (
        attribution[ranked_faults[0]]["downtime_s"] > 0
        or attribution[ranked_faults[0]]["count"] > 0
    ):
        dominant_fault = ranked_faults[0]

    return {
        "generated_at": ref_local.isoformat(),
        "days": clean_days,
        "score": score,
        "grade": grade,
        "uptime_pct": overall["uptime_pct"],
        "outage_count": overall["count"],
        "total_downtime_s": overall["total_downtime_s"],
        "dominant_fault": dominant_fault,
        "attribution": attribution,
        "telemetry": {
            "latency_spikes": spike_count,
            "loss_bursts": burst_count,
            "roams": roam_count,
            "rf_stirs": rf_stir_count,
        },
        "peak_issue_window": peak_window,
        "hourly_weights": [round(w, 2) for w in hour_weights],
        "daily_buckets": daily_buckets,
        "daily_scores": daily_scores,
        "sparkline": sparkline,
        "devices": devices,
    }


def compact_weekly_summary(report: dict[str, Any]) -> dict[str, Any]:
    """Extract a compact, bounded summary for `daemon-status.json` and
    protocol-v4 `desktop_status.weekly_summary`."""
    attr = report.get("attribution") or {}
    devs = report.get("devices") or {}
    tel = report.get("telemetry") or {}
    return {
        "days": report.get("days", 7.0),
        "score": int(report.get("score", 100)),
        "grade": str(report.get("grade", "A")),
        "uptime_pct": float(report.get("uptime_pct", 100.0)),
        "outage_count": int(report.get("outage_count", 0)),
        "total_downtime_s": float(report.get("total_downtime_s", 0.0)),
        "dominant_fault": str(report.get("dominant_fault", "none")),
        "wan_outages": int((attr.get("wan") or {}).get("count", 0)),
        "wan_downtime_s": float((attr.get("wan") or {}).get("downtime_s", 0.0)),
        "router_outages": int((attr.get("router") or {}).get("count", 0)),
        "router_downtime_s": float((attr.get("router") or {}).get("downtime_s", 0.0)),
        "wifi_outages": int((attr.get("wifi") or {}).get("count", 0)),
        "wifi_downtime_s": float((attr.get("wifi") or {}).get("downtime_s", 0.0)),
        "latency_spikes": int(tel.get("latency_spikes", 0)),
        "roams": int(tel.get("roams", 0)),
        "peak_issue_window": report.get("peak_issue_window"),
        "sparkline": str(report.get("sparkline") or ""),
        "daily_scores": list(report.get("daily_scores") or [])[-7:],
        "new_lan_count": int(devs.get("new_lan_count", 0)),
        "new_ble_count": int(devs.get("new_ble_count", 0)),
        "unconfirmed_lan_count": int(devs.get("unconfirmed_lan_count", 0)),
        "top_unconfirmed": [
            {
                "kind": d.get("kind"),
                "id": d.get("id"),
                "alias": d.get("alias"),
                "vendor": d.get("vendor"),
                "trust_state": d.get("trust_state"),
                "days_seen": d.get("days_seen"),
                "dwell_ewma_s": d.get("dwell_ewma_s"),
            }
            for d in (devs.get("top_unconfirmed") or [])[:3]
        ],
    }


class WeeklySummaryCache:
    """TTL cache so 5s daemon status ticks compute the 7d summary at most once
    per `ttl_s` (default 60s)."""

    def __init__(self, *, ttl_s: float = 60.0, monotonic=time.monotonic) -> None:
        self._ttl_s = max(1.0, float(ttl_s))
        self._monotonic = monotonic
        self._cached_at: float | None = None
        self._cached: dict[str, Any] | None = None

    def invalidate(self) -> None:
        self._cached_at = None
        self._cached = None

    def get(self, **kwargs: Any) -> dict[str, Any]:
        now_m = self._monotonic()
        if (
            self._cached is not None
            and self._cached_at is not None
            and (now_m - self._cached_at) < self._ttl_s
        ):
            return self._cached
        summary = compact_weekly_summary(build_weekly_report(**kwargs))
        self._cached = summary
        self._cached_at = now_m
        return summary


def _format_dwell(seconds: float) -> str:
    s = max(0.0, float(seconds))
    if s >= 3600:
        return f"{s / 3600.0:.1f}h"
    if s >= 60:
        return f"{s / 60.0:.0f}m"
    return f"{s:.0f}s"


def render_weekly_report_text(report: dict[str, Any]) -> str:
    """Render a localized terminal summary of `report`."""
    days = report["days"]
    score = report["score"]
    grade = report["grade"]
    up = report["uptime_pct"]
    out_n = report["outage_count"]
    down_s = report["total_downtime_s"]
    spark = report.get("sparkline") or "—"
    peak = report.get("peak_issue_window")
    attr = report["attribution"]
    tel = report["telemetry"]
    devs = report["devices"]

    lines: list[str] = [
        t(
            "diting {days:g}d network report — score {score}/100 [{grade}] · uptime {up:.2f}%",
            days=days,
            score=score,
            grade=grade,
            up=up,
        ),
        "  "
        + t(
            "stability trend: {spark} · outages {n} ({down:.1f}s) · spikes {spikes} · roams {roams}",
            spark=spark,
            n=out_n,
            down=down_s,
            spikes=tel["latency_spikes"],
            roams=tel["roams"],
        ),
        "  "
        + t(
            "fault attribution: ISP/WAN {wan_n} ({wan_s:.1f}s) · router {rtr_n} ({rtr_s:.1f}s) · Wi-Fi {wifi_n} ({wifi_s:.1f}s)",
            wan_n=attr["wan"]["count"],
            wan_s=attr["wan"]["downtime_s"],
            rtr_n=attr["router"]["count"],
            rtr_s=attr["router"]["downtime_s"],
            wifi_n=attr["wifi"]["count"],
            wifi_s=attr["wifi"]["downtime_s"],
        ),
    ]
    if peak:
        lines.append("  " + t("peak jitter window: {window} (local time)", window=peak))
    else:
        lines.append("  " + t("peak jitter window: (no recurring jitter window)"))

    lines.append(
        "  "
        + t(
            "devices ({days:g}d): {new_lan} new LAN · {unconf} unconfirmed LAN · {new_ble} new BLE",
            days=days,
            new_lan=devs["new_lan_count"],
            unconf=devs["unconfirmed_lan_count"],
            new_ble=devs["new_ble_count"],
        )
    )
    top_unconf = devs.get("top_unconfirmed") or []
    if top_unconf:
        lines.append("  " + t("unconfirmed lingering devices:"))
        for item in top_unconf:
            label = item.get("alias") or item.get("id") or "?"
            vendor = f" ({item['vendor']})" if item.get("vendor") else ""
            dwell = _format_dwell(float(item.get("dwell_ewma_s") or 0.0))
            lines.append(
                "    "
                + t(
                    "[{kind}] {label}{vendor} — {days_seen}d seen · avg dwell {dwell} · {state}",
                    kind=str(item.get("kind") or "").upper(),
                    label=label,
                    vendor=vendor,
                    days_seen=item.get("days_seen", 1),
                    dwell=dwell,
                    state=t(str(item.get("trust_state") or "unconfirmed")),
                )
            )
    else:
        lines.append("  " + t("(no unconfirmed lingering devices)"))
    return "\n".join(lines)


def render_weekly_report_markdown(report: dict[str, Any]) -> str:
    """Render a localized Markdown weekly digest suitable for clipboard / notes."""
    days = report["days"]
    score = report["score"]
    grade = report["grade"]
    up = report["uptime_pct"]
    attr = report["attribution"]
    tel = report["telemetry"]
    devs = report["devices"]
    peak = report.get("peak_issue_window") or t("(no recurring jitter window)")

    md: list[str] = [
        "# "
        + t(
            "diting {days:g}d Network & Device Report",
            days=days,
        ),
        "",
        f"- **{t('Stability Score')}**: `{score}/100` (`{grade}`) · `{report.get('sparkline') or '—'}`",
        f"- **{t('Uptime')}**: `{up:.2f}%` ({report['outage_count']} {t('outages')}, `{report['total_downtime_s']:.1f}s`)",
        f"- **{t('Fault Attribution')}**: ISP/WAN `{attr['wan']['count']}` (`{attr['wan']['downtime_s']:.1f}s`) · "
        f"Router `{attr['router']['count']}` (`{attr['router']['downtime_s']:.1f}s`) · "
        f"Wi-Fi `{attr['wifi']['count']}` (`{attr['wifi']['downtime_s']:.1f}s`)",
        f"- **{t('Peak Jitter Window')}**: `{peak}` ({t('latency spikes')}: `{tel['latency_spikes']}`, {t('roams')}: `{tel['roams']}`)",
        f"- **{t('Device Activity')}**: `{devs['new_lan_count']}` {t('new LAN')} · `{devs['unconfirmed_lan_count']}` {t('unconfirmed LAN')} · `{devs['new_ble_count']}` {t('new BLE')}",
    ]
    top_unconf = devs.get("top_unconfirmed") or []
    if top_unconf:
        md.append("")
        md.append(f"## {t('Unconfirmed Lingering Devices')}")
        for item in top_unconf:
            label = item.get("alias") or item.get("id") or "?"
            vendor = f" ({item['vendor']})" if item.get("vendor") else ""
            dwell = _format_dwell(float(item.get("dwell_ewma_s") or 0.0))
            md.append(
                f"- `[{str(item.get('kind') or '').upper()}]` **{label}**{vendor} — "
                f"`{item.get('days_seen', 1)}d` · `{dwell}` · `{t(str(item.get('trust_state') or 'unconfirmed'))}`"
            )
    return "\n".join(md)
