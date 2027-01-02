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
import socket
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from .familiarity import (
    _is_non_identifying_mfg_hex,
    default_store_path as default_familiarity_path,
)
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
    if score >= 45:
        return "D"
    return "F"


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


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return (
            dt.replace(tzinfo=timezone.utc)
            if dt.tzinfo is None
            else dt.astimezone(timezone.utc)
        )
    except ValueError:
        return None


def _read_recent_log_events_with_span(
    logs_dirs: list[Path],
    *,
    cutoff_utc: datetime,
    ref_utc: datetime,
    target_tz: tzinfo | None = None,
) -> tuple[list[dict[str, Any]], datetime | None]:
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
    earliest_utc: datetime | None = None
    wanted_types = {"latency_spike", "loss_burst", "roam", "rf_stir"}
    for p in candidates:
        try:
            size = p.stat().st_size
            with p.open("rb") as fh:
                head_raw = fh.read(min(4096, size))
                for hline in head_raw.decode("utf-8", errors="replace").splitlines():
                    if not hline or '"ts"' not in hline:
                        continue
                    try:
                        hobj = json.loads(hline)
                    except ValueError:
                        continue
                    if isinstance(hobj, dict):
                        h_dt = _parse_iso_utc(hobj.get("ts"))
                        if h_dt is not None and h_dt <= ref_utc:
                            if earliest_utc is None or h_dt < earliest_utc:
                                earliest_utc = h_dt
                            break
                if size > _MAX_LOG_TAIL_BYTES:
                    fh.seek(size - _MAX_LOG_TAIL_BYTES, os.SEEK_SET)
                    raw = fh.read()
                    nl = raw.find(b"\n")
                    raw = raw[nl + 1 :] if nl >= 0 else b""
                else:
                    fh.seek(0, os.SEEK_SET)
                    raw = fh.read()
            text = raw.decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if not line or '"ts"' not in line:
                continue
            if earliest_utc is None:
                try:
                    probe_obj = json.loads(line)
                except ValueError:
                    probe_obj = None
                if isinstance(probe_obj, dict):
                    p_dt = _parse_iso_utc(probe_obj.get("ts"))
                    if p_dt is not None and p_dt <= ref_utc:
                        earliest_utc = p_dt
            if '"type"' not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            dt_utc = _parse_iso_utc(obj.get("ts"))
            if dt_utc is None:
                continue
            if dt_utc <= ref_utc and (earliest_utc is None or dt_utc < earliest_utc):
                earliest_utc = dt_utc
            ev_type = obj.get("type")
            if ev_type not in wanted_types:
                continue
            if cutoff_utc <= dt_utc <= ref_utc:
                obj["_dt_utc"] = dt_utc
                obj["_dt_local"] = (
                    dt_utc.astimezone(target_tz)
                    if target_tz is not None
                    else dt_utc.astimezone()
                )
                events.append(obj)
    return events, earliest_utc


def _read_recent_log_events(
    logs_dirs: list[Path],
    *,
    cutoff_utc: datetime,
    ref_utc: datetime,
    target_tz: tzinfo | None = None,
) -> list[dict[str, Any]]:
    events, _ = _read_recent_log_events_with_span(
        logs_dirs,
        cutoff_utc=cutoff_utc,
        ref_utc=ref_utc,
        target_tz=target_tz,
    )
    return events


_ISOLATED_ROUTER_COPP_MAX_S = 30.0
_ISOLATED_ROUTER_UNROUTED_MIN_S = 300.0
_OUTAGE_OVERLAP_PAD_S = 15.0


def _split_isolated_router_artifacts(
    outages: list[OutageRecord],
) -> tuple[list[OutageRecord], list[tuple[float, float]]]:
    """Separate real data-plane outages from isolated `router` `loss_burst`
    artifacts that have zero overlapping `wan` or `wifi` outage:
    - brief `< 30 s` gateway ICMP CoPP rate-limiting blips, and
    - sustained `> 300 s` unassociated commute / stealth-ICMP spans where
      upstream WAN/Wi-Fi never recorded an outage.
    Returns `(kept_outages, filtered_windows_utc)`.
    """
    if not outages:
        return [], []
    non_router_spans: list[tuple[float, float]] = []
    for rec in outages:
        if rec.target == "router":
            continue
        st = _parse_iso_utc(rec.started_at)
        if st is None:
            continue
        en = _parse_iso_utc(rec.ended_at)
        st_s = st.timestamp()
        en_s = en.timestamp() if en is not None else (st_s + max(0.0, float(rec.duration_s)))
        non_router_spans.append((st_s - _OUTAGE_OVERLAP_PAD_S, en_s + _OUTAGE_OVERLAP_PAD_S))

    kept: list[OutageRecord] = []
    filtered_windows: list[tuple[float, float]] = []
    for rec in outages:
        dur_s = float(rec.duration_s)
        # Laptop away / lid-sleep / commute gaps (`target="wifi", cause="disassociated"`
        # lasting > 5 minutes) reflect the Mac leaving Wi-Fi coverage rather than
        # an active network outage; short `< 300s` disassociations remain counted.
        if (
            rec.target == "wifi"
            and rec.cause == "disassociated"
            and dur_s > _ISOLATED_ROUTER_UNROUTED_MIN_S
        ):
            st = _parse_iso_utc(rec.started_at)
            if st is not None:
                en = _parse_iso_utc(rec.ended_at)
                st_s = st.timestamp()
                en_s = en.timestamp() if en is not None else (st_s + max(0.0, dur_s))
                filtered_windows.append((st_s - 5.0, en_s + 5.0))
                continue
        if (
            rec.target == "router"
            and rec.cause == "loss_burst"
            and (
                dur_s < _ISOLATED_ROUTER_COPP_MAX_S
                or dur_s > _ISOLATED_ROUTER_UNROUTED_MIN_S
            )
        ):
            st = _parse_iso_utc(rec.started_at)
            if st is not None:
                en = _parse_iso_utc(rec.ended_at)
                st_s = st.timestamp()
                en_s = (
                    en.timestamp()
                    if en is not None
                    else (st_s + max(0.0, dur_s))
                )
                overlaps = any(
                    not (en_s < w_st or st_s > w_en)
                    for (w_st, w_en) in non_router_spans
                )
                if not overlaps:
                    filtered_windows.append((st_s - 5.0, en_s + 5.0))
                    continue
        kept.append(rec)
    return kept, filtered_windows


def _filter_isolated_router_copp_blips(
    outages: list[OutageRecord],
) -> list[OutageRecord]:
    kept, _ = _split_isolated_router_artifacts(outages)
    return kept


def _clean_ble_familiarity_ident(raw_ident: str) -> tuple[str | None, bool]:
    """Normalize a BLE familiarity identifier (`ident` after `ble:`) for human
    display and return `(clean_label_or_None, is_ephemeral_noise)`.

    - `vn:<vid>/<name>` -> `<name>` (never leaking raw `vn:None/` prefix)
    - `sd:<id>` -> `<id>`
    - all-zero payloads or rotating Continuity/CDP hex (`0600...`, `4c00...`,
      `7500...`) -> `(None, True)` so they never inflate newcomer counts or
      pollute `top_unconfirmed`.
    """
    if not raw_ident:
        return None, True
    if raw_ident.startswith("vn:"):
        slash = raw_ident.find("/")
        name = raw_ident[slash + 1 :].strip() if slash >= 0 else ""
        return (name or None), (not bool(name))
    if raw_ident.startswith("sd:"):
        sd_val = raw_ident[3:].strip()
        return (sd_val or None), (not bool(sd_val))
    if raw_ident.startswith(("ruuvi:", "ibeacon:")):
        return raw_ident, False
    # Check if raw_ident is pure hex (legacy/raw manufacturer payload key).
    is_hex = len(raw_ident) >= 8 and len(raw_ident) % 2 == 0 and all(
        c in "0123456789abcdefABCDEF" for c in raw_ident
    )
    if is_hex and _is_non_identifying_mfg_hex(raw_ident):
        return None, True
    if all(c == "0" for c in raw_ident):
        return None, True
    return raw_ident, False


def _local_self_names() -> set[str]:
    names: set[str] = set()
    for raw in (socket.gethostname(),):
        clean = (raw or "").strip().lower()
        if not clean:
            continue
        names.add(clean)
        if clean.endswith(".local"):
            names.add(clean[:-6])
    return names


def _outage_duration_weight(rec: OutageRecord) -> float:
    """Duration-weighted outage incident points (<15s: 0.6, 15-60s: 1.5, >=60s: 3.0)."""
    dur = max(0.0, float(rec.duration_s))
    if dur < 15.0:
        return 0.6
    if dur < 60.0:
        return 1.5
    return 3.0


def _compute_score(
    *,
    window_s: float,
    total_downtime_s: float,
    monitored_window_s: float | None = None,
    weighted_outage_pts: float | None = None,
    wan_count: int = 0,
    router_count: int = 0,
    wifi_count: int = 0,
    spike_count: int = 0,
    burst_count: int = 0,
) -> int:
    clean_window_s = max(1.0, float(window_s))
    obs_s = clean_window_s if monitored_window_s is None else float(monitored_window_s)
    # Use at least a 1-day denominator (capped by window_s) so a brief blip
    # right after daemon install is normalized fairly per monitored day.
    eff_window_s = max(min(clean_window_s, 86400.0), min(clean_window_s, obs_s))
    monitored_days = max(1.0, eff_window_s / 86400.0)

    downtime_ratio = min(1.0, max(0.0, total_downtime_s / eff_window_s))
    # 1% downtime -> -15 pts; >= 3.67% downtime -> -55 pts cap.
    downtime_penalty = min(55.0, downtime_ratio * 1500.0)

    if weighted_outage_pts is None:
        weighted_outage_pts = (
            (wan_count * 3.0) + (router_count * 3.0) + (wifi_count * 2.0)
        )
    outage_rate_per_day = max(0.0, float(weighted_outage_pts)) / monitored_days
    outage_penalty = min(30.0, outage_rate_per_day * 2.5)

    # 15+ spikes/day approaches the -15 cap (1.0 pt per spike/day).
    spike_rate_per_day = max(0.0, float(spike_count)) / monitored_days
    spike_penalty = min(15.0, spike_rate_per_day * 1.0)

    # Standalone loss bursts (excluding bursts already covered by OutageRecords).
    burst_rate_per_day = max(0.0, float(burst_count)) / monitored_days
    burst_penalty = min(10.0, burst_rate_per_day * 2.0)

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


def _is_locally_administered_mac(mac: str) -> bool:
    parts = mac.strip().lower().split(":")
    if len(parts) != 6:
        return False
    try:
        first_octet = int(parts[0], 16)
    except ValueError:
        return False
    return bool(first_octet & 0x02) and not bool(first_octet & 0x01)


def _ip_in_subnet_spec(ip_str: str | None, subnet_spec: str | None) -> bool:
    """Return True if ``ip_str`` falls inside any CIDR/IP in ``subnet_spec``
    (or when either input is absent/unparseable)."""
    import ipaddress

    if not ip_str or not subnet_spec:
        return True
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return True
    nets: list[ipaddress._BaseNetwork] = []
    for raw_tok in subnet_spec.split(","):
        tok = raw_tok.strip()
        if not tok:
            continue
        if "/" not in tok:
            tok = f"{tok}/24"
        try:
            net = ipaddress.ip_network(tok, strict=False)
        except ValueError:
            continue
        if net.version == addr.version:
            nets.append(net)
    if not nets:
        return True
    return any(addr in net for net in nets)


def _analyze_familiarity_devices(
    path: Path,
    *,
    cutoff_local: datetime,
    ref_local: datetime,
    active_scene: str | None = None,
    active_ssid: str | None = None,
    active_subnet: str | None = None,
    active_lan_macs: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    from .familiarity import _is_stale_raw_ble_key
    from .i18n import t

    empty = {
        "new_lan_count": 0,
        "new_ble_count": 0,
        "active_lan_count": 0,
        "unconfirmed_lan_count": 0,
        "active_unconfirmed_lan_count": 0,
        "top_unconfirmed": [],
    }
    if not path.is_file():
        return empty
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(doc, dict):
        return empty
    nested = doc.get("records")
    records = nested if isinstance(nested, dict) else doc

    cutoff_day = cutoff_local.date().isoformat()
    ref_day = ref_local.date().isoformat()
    ma_l, ma_m, ma_s = load_ouis_layered()
    self_names = _local_self_names()
    live_macs = {
        m.strip().lower()
        for m in (active_lan_macs or ())
        if isinstance(m, str) and m.strip()
    }
    new_lan = 0
    new_ble = 0
    active_lan = 0
    unconfirmed_lan = 0
    active_unconfirmed_lan = 0
    candidates: list[tuple[tuple[int, int, int, int, int, float, int], dict[str, Any]]] = []

    for key, raw in records.items():
        if not isinstance(key, str) or not isinstance(raw, dict):
            continue
        if (
            key.startswith("alert:")
            or key.startswith("ble:vg:")
            or _is_stale_raw_ble_key(key)
        ):
            continue
        kind = str(raw.get("kind") or "")
        if kind not in ("lan", "ble"):
            continue
        ident = key.split(":", 1)[1] if ":" in key else key
        ble_label: str | None = None
        if kind == "ble":
            ble_label, is_noise_ble = _clean_ble_familiarity_ident(ident)
            if is_noise_ble or ble_label is None:
                continue
            low_ble = ble_label.lower()
            if low_ble in self_names:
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

        # Scope home LAN warnings away from foreign office/public peers when
        # scene/SSID provenance is recorded on the LAN entity.
        raw_scenes = raw.get("scenes_seen")
        scenes_seen = (
            {s for s in raw_scenes if isinstance(s, str) and s}
            if isinstance(raw_scenes, list)
            else set()
        )
        rec_ssid = (
            raw.get("last_ssid").strip()
            if isinstance(raw.get("last_ssid"), str) and raw.get("last_ssid").strip()
            else None
        )
        last_ip = (
            raw.get("last_ip").strip()
            if isinstance(raw.get("last_ip"), str) and raw.get("last_ip").strip()
            else None
        )
        is_live_here = kind == "lan" and ident.lower() in live_macs
        if kind == "lan" and active_scene == "home":
            if scenes_seen and "home" not in scenes_seen:
                continue
            if (
                not scenes_seen
                and active_ssid
                and rec_ssid
                and rec_ssid != active_ssid
            ):
                continue
            if not is_live_here and active_subnet:
                if last_ip and not _ip_in_subnet_spec(last_ip, active_subnet):
                    continue
                if not scenes_seen and not rec_ssid and not last_ip:
                    continue
            elif (
                not is_live_here
                and active_ssid
                and live_macs
                and not scenes_seen
                and not rec_ssid
                and not last_ip
            ):
                continue

        if kind == "lan":
            active_lan += 1
            if is_new:
                new_lan += 1
        elif kind == "ble" and is_new:
            # Exclude single-sighting transient iBeacon / raw-hex street beacons
            # from inflating `new_ble_count` while counting named/decoded BLE devices.
            is_raw_hex_ident = (
                len(ident) >= 8
                and (len(ident) % 2) == 0
                and all(ch in "0123456789abcdefABCDEF" for ch in ident)
            )
            if (
                (ident.startswith("ibeacon:") or is_raw_hex_ident)
                and days_seen < 2
                and dwell_s < 60.0
                and sightings < 3
            ):
                pass
            else:
                new_ble += 1

        trust_state = raw.get("trust_state")
        trusted = bool(raw.get("trusted", False)) or trust_state == "confirmed"
        if kind == "lan" and not trusted:
            unconfirmed_lan += 1
            if is_live_here or (
                not live_macs and (ref_local - last_dt).total_seconds() <= 600.0
            ):
                active_unconfirmed_lan += 1

        if trusted:
            continue
        if kind == "ble" and days_seen < 2 and trust_state != "suspicious":
            continue

        alias = (
            raw.get("alias").strip()
            if isinstance(raw.get("alias"), str) and raw.get("alias").strip()
            else None
        )
        label = (
            raw.get("label").strip()
            if isinstance(raw.get("label"), str) and raw.get("label").strip()
            else None
        )
        device_class = (
            raw.get("device_class").strip()
            if isinstance(raw.get("device_class"), str) and raw.get("device_class").strip()
            else None
        )
        vendor: str | None = None
        is_random_mac = False
        has_named_context = bool(alias or label)
        if kind == "lan":
            is_random_mac = _is_locally_administered_mac(ident)
            vendor = lookup_oui_vendor(ident, ma_l=ma_l, ma_m=ma_m, ma_s=ma_s)
            if is_random_mac and vendor is None and not alias:
                short_mac = (
                    f"{ident[:5]}…{ident[-5:]}" if len(ident) >= 17 else ident
                )
                if label:
                    display_id = f"{label} ({short_mac})"
                else:
                    display_id = f"{t('Private Wi-Fi Device')} ({short_mac})"
            elif label and not alias:
                display_id = f"{label} ({ident})"
            else:
                display_id = ident
        else:
            assert ble_label is not None
            display_id = ble_label[:16] + "…" if len(ble_label) > 18 else ble_label

        entry: dict[str, Any] = {
            "kind": kind,
            "id": display_id,
            "raw_id": ident,
            "trust_state": (
                trust_state
                if trust_state in ("unconfirmed", "suspicious")
                else "unconfirmed"
            ),
            "days_seen": days_seen,
            "dwell_ewma_s": dwell_s,
            "total_sightings": sightings,
            "is_new": is_new,
            "active_now": is_live_here,
            "last_seen": last_str,
        }
        if alias:
            entry["alias"] = alias
        if label:
            entry["label"] = label
        if device_class:
            entry["device_class"] = device_class
        if last_ip:
            entry["last_ip"] = last_ip
        if is_random_mac:
            entry["is_randomised_mac"] = True
        if vendor:
            entry["vendor"] = vendor
        if isinstance(first_str, str):
            entry["first_seen_ever"] = first_str
        rank_key = (
            1 if entry["trust_state"] == "suspicious" else 0,
            1 if is_live_here else 0,
            1 if kind == "lan" else 0,
            days_seen,
            1 if (has_named_context or vendor) else 0,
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
        "active_unconfirmed_lan_count": active_unconfirmed_lan,
        "top_unconfirmed": [item[1] for item in candidates[:5]],
    }


def build_weekly_report(
    *,
    days: float = 7.0,
    now: datetime | None = None,
    outage_store: OutageStore | None = None,
    familiarity_path: Path | None = None,
    logs_dirs: list[Path] | None = None,
    active_scene: str | None = None,
    active_ssid: str | None = None,
    active_subnet: str | None = None,
    active_lan_macs: set[str] | frozenset[str] | None = None,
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
    raw_outages: list[OutageRecord] = store.read_recent(days=clean_days, now=ref_utc)
    outages, filtered_router_windows_utc = _split_isolated_router_artifacts(raw_outages)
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
    log_events, earliest_log_utc = _read_recent_log_events_with_span(
        resolved_logs,
        cutoff_utc=cutoff_utc,
        ref_utc=ref_utc,
        target_tz=target_tz,
    )

    outage_windows_utc: list[tuple[float, float]] = []
    earliest_outage_utc: datetime | None = None
    for rec in outages:
        st_utc = _parse_iso_utc(rec.started_at)
        en_utc = _parse_iso_utc(rec.ended_at)
        if st_utc is not None:
            if earliest_outage_utc is None or st_utc < earliest_outage_utc:
                earliest_outage_utc = st_utc
            end_epoch = (
                en_utc.timestamp()
                if en_utc is not None
                else st_utc.timestamp() + max(0.0, rec.duration_s)
            )
            outage_windows_utc.append((st_utc.timestamp() - 5.0, end_epoch + 5.0))

    earliest_candidates = [
        dt for dt in (earliest_log_utc, earliest_outage_utc) if dt is not None
    ]
    earliest_observed_utc = min(earliest_candidates) if earliest_candidates else None

    def _overlaps_recorded_outage(ev_epoch: float) -> bool:
        return any(ws <= ev_epoch <= we for ws, we in outage_windows_utc)

    def _overlaps_filtered_router_artifact(ev_epoch: float) -> bool:
        return any(ws <= ev_epoch <= we for ws, we in filtered_router_windows_utc)

    spike_count = 0
    burst_count = 0
    standalone_burst_count = 0
    roam_count = 0
    rf_stir_count = 0
    hour_weights = [0.0] * 24
    spikes_by_day: dict[str, int] = {}
    standalone_bursts_by_day: dict[str, int] = {}

    for ev in log_events:
        ev_type = ev.get("type")
        dt_local: datetime = ev["_dt_local"]
        dt_utc: datetime = ev.get("_dt_utc") or dt_local.astimezone(timezone.utc)
        day_key = dt_local.date().isoformat()
        h = dt_local.hour
        if ev_type == "latency_spike":
            spike_count += 1
            spikes_by_day[day_key] = spikes_by_day.get(day_key, 0) + 1
            hour_weights[h] += 1.0
        elif ev_type == "loss_burst":
            ev_ts = dt_utc.timestamp()
            if (
                ev.get("target") == "router"
                and _overlaps_filtered_router_artifact(ev_ts)
            ):
                continue
            burst_count += 1
            if not _overlaps_recorded_outage(ev_ts):
                standalone_burst_count += 1
                standalone_bursts_by_day[day_key] = (
                    standalone_bursts_by_day.get(day_key, 0) + 1
                )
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
    first_monitored_date = (
        earliest_observed_utc.astimezone(target_tz).date()
        if earliest_observed_utc is not None
        else None
    )
    outages_by_day: dict[str, list[OutageRecord]] = {}
    for rec in outages:
        try:
            s_local = datetime.fromisoformat(rec.started_at).astimezone(target_tz)
        except ValueError:
            continue
        try:
            e_local = datetime.fromisoformat(rec.ended_at).astimezone(target_tz)
        except ValueError:
            e_local = s_local + timedelta(seconds=max(0.0, rec.duration_s))
        if e_local < s_local:
            e_local = s_local
        first_d = max(start_date, s_local.date())
        last_d = min(ref_local.date(), e_local.date())
        if s_local == e_local:
            if start_date <= s_local.date() <= ref_local.date():
                outages_by_day.setdefault(s_local.date().isoformat(), []).append(rec)
            continue
        s_epoch = s_local.astimezone(timezone.utc).timestamp()
        e_epoch = e_local.astimezone(timezone.utc).timestamp()
        cur_d = first_d
        while cur_d <= last_d:
            d_start = datetime.combine(cur_d, datetime.min.time(), tzinfo=target_tz)
            d_end = min(
                ref_local,
                datetime.combine(cur_d + timedelta(days=1), datetime.min.time(), tzinfo=target_tz),
            )
            ov_s = max(s_epoch, d_start.astimezone(timezone.utc).timestamp())
            ov_e = min(e_epoch, d_end.astimezone(timezone.utc).timestamp())
            if ov_e > ov_s:
                clipped = replace(
                    rec,
                    started_at=datetime.fromtimestamp(ov_s, tz=timezone.utc).astimezone(target_tz).isoformat(),
                    ended_at=datetime.fromtimestamp(ov_e, tz=timezone.utc).astimezone(target_tz).isoformat(),
                    duration_s=round(ov_e - ov_s, 3),
                )
                outages_by_day.setdefault(cur_d.isoformat(), []).append(clipped)
            cur_d += timedelta(days=1)

    daily_buckets: list[dict[str, Any]] = []
    monitored_day_weights: list[tuple[int, float]] = []
    for offset in range(num_buckets):
        d = start_date + timedelta(days=offset)
        d_iso = d.isoformat()
        day_recs = outages_by_day.get(d_iso, [])
        d_spikes = spikes_by_day.get(d_iso, 0)
        d_standalone_bursts = standalone_bursts_by_day.get(d_iso, 0)
        is_monitored_day = (
            True
            if first_monitored_date is None
            else (d >= first_monitored_date)
        )
        if not is_monitored_day and not day_recs and d_spikes == 0:
            daily_buckets.append({
                "date": d_iso,
                "monitored": False,
                "score": None,
                "outages": 0,
                "downtime_s": 0.0,
                "spikes": 0,
            })
            continue
        day_start = datetime.combine(d, datetime.min.time(), tzinfo=target_tz)
        full_day_end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=target_tz)
        full_day_s = max(
            3600.0,
            (full_day_end.astimezone(timezone.utc) - day_start.astimezone(timezone.utc)).total_seconds(),
        )
        eff_day_start = day_start
        if earliest_observed_utc is not None:
            earliest_local = earliest_observed_utc.astimezone(target_tz)
            if earliest_local > eff_day_start and earliest_local < full_day_end:
                eff_day_start = earliest_local
        day_end = min(ref_local, full_day_end)
        span_s = max(
            1.0,
            (day_end.astimezone(timezone.utc) - day_start.astimezone(timezone.utc)).total_seconds(),
        )
        obs_span_s = max(
            3600.0,
            (day_end.astimezone(timezone.utc) - eff_day_start.astimezone(timezone.utc)).total_seconds(),
        )
        day_sum = summarize_outages(day_recs, days=span_s / 86400.0, now=day_end)
        d_weighted = sum(_outage_duration_weight(r) for r in day_recs)
        d_score = _compute_score(
            window_s=full_day_s,
            monitored_window_s=full_day_s,
            total_downtime_s=day_sum["total_downtime_s"],
            weighted_outage_pts=d_weighted,
            spike_count=d_spikes,
            burst_count=d_standalone_bursts,
        )
        monitored_day_weights.append((d_score, obs_span_s))
        daily_buckets.append({
            "date": d_iso,
            "monitored": True,
            "score": d_score,
            "outages": len(day_recs),
            "downtime_s": day_sum["total_downtime_s"],
            "spikes": d_spikes,
        })

    if earliest_observed_utc is not None:
        eff_start_utc = max(cutoff_utc, earliest_observed_utc)
        monitored_window_s = max(
            86400.0,
            min(window_s, (ref_utc - eff_start_utc).total_seconds()),
        )
    else:
        monitored_window_s = window_s

    total_weighted_outages = sum(_outage_duration_weight(r) for r in outages)
    raw_score = _compute_score(
        window_s=window_s,
        monitored_window_s=monitored_window_s,
        total_downtime_s=overall["total_downtime_s"],
        weighted_outage_pts=total_weighted_outages,
        spike_count=spike_count,
        burst_count=standalone_burst_count,
    )
    daily_scores = [
        int(b["score"]) for b in daily_buckets if b.get("score") is not None
    ]
    if len(monitored_day_weights) >= 2:
        # Prevent cross-midnight penalty stacking when a ~24h monitored span
        # straddles two calendar days: align overall score with the duration-
        # weighted monitored daily buckets and never score below min(daily_scores).
        total_w = sum(w for _s, w in monitored_day_weights)
        weighted_daily = int(
            round(
                sum(s * w for s, w in monitored_day_weights) / max(1.0, total_w)
            )
        )
        score = max(min(daily_scores), min(100, max(raw_score, weighted_daily) if raw_score < min(daily_scores) else weighted_daily))
    else:
        score = raw_score
    grade = _score_to_grade(score)
    sparkline = _scores_to_sparkline(daily_scores)
    peak_window = _detect_peak_issue_window(hour_weights)

    fam_file = familiarity_path if familiarity_path is not None else default_familiarity_path()
    eff_scene = active_scene
    eff_ssid = active_ssid
    eff_subnet = active_subnet
    eff_macs = active_lan_macs
    if familiarity_path is None and (eff_subnet is None or eff_macs is None):
        try:
            from .daemon import read_daemon_inventory

            inv = read_daemon_inventory(max_age_s=60.0)
            if isinstance(inv, dict):
                if eff_scene is None and isinstance(inv.get("scene"), str):
                    eff_scene = inv["scene"]
                if eff_ssid is None and isinstance(inv.get("ssid"), str):
                    eff_ssid = inv["ssid"]
                if eff_subnet is None and isinstance(inv.get("subnet"), str):
                    eff_subnet = inv["subnet"]
                if eff_macs is None and isinstance(inv.get("lan_hosts"), list):
                    eff_macs = frozenset(
                        str(item.get("mac")).strip().lower()
                        for item in inv["lan_hosts"]
                        if isinstance(item, dict) and item.get("mac")
                    )
        except Exception:  # noqa: BLE001
            pass
    devices = _analyze_familiarity_devices(
        fam_file,
        cutoff_local=cutoff_local,
        ref_local=ref_local,
        active_scene=eff_scene,
        active_ssid=eff_ssid,
        active_subnet=eff_subnet,
        active_lan_macs=eff_macs,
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
        "daily_buckets": [
            {
                "date": b.get("date"),
                "score": b.get("score"),
                "outages": int(b.get("outages", 0)),
                "downtime_s": float(b.get("downtime_s", 0.0)),
                "spikes": int(b.get("spikes", 0)),
                "monitored": bool(b.get("monitored", True)),
            }
            for b in (report.get("daily_buckets") or [])[-7:]
            if isinstance(b, dict)
        ],
        "new_lan_count": int(devs.get("new_lan_count", 0)),
        "new_ble_count": int(devs.get("new_ble_count", 0)),
        "unconfirmed_lan_count": int(devs.get("unconfirmed_lan_count", 0)),
        "active_unconfirmed_lan_count": int(
            devs.get("active_unconfirmed_lan_count", 0)
        ),
        "top_unconfirmed": [
            {
                "kind": d.get("kind"),
                "id": d.get("id"),
                "raw_id": d.get("raw_id") or d.get("id"),
                "alias": d.get("alias"),
                "label": d.get("label"),
                "device_class": d.get("device_class"),
                "last_ip": d.get("last_ip"),
                "active_now": bool(d.get("active_now", False)),
                "is_randomised_mac": bool(d.get("is_randomised_mac", False)),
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
    per `ttl_s` (default 60s), while invalidating immediately whenever
    `diting-familiarity.json` is mutated by trust/alias actions."""

    def __init__(self, *, ttl_s: float = 60.0, monotonic=time.monotonic) -> None:
        self._ttl_s = max(1.0, float(ttl_s))
        self._monotonic = monotonic
        self._cached_at: float | None = None
        self._cached_ctx: tuple[Any, ...] | None = None
        self._cached: dict[str, Any] | None = None

    def invalidate(self) -> None:
        self._cached_at = None
        self._cached_ctx = None
        self._cached = None

    def get(self, **kwargs: Any) -> dict[str, Any]:
        now_m = self._monotonic()
        fam_file = (
            kwargs.get("familiarity_path")
            if kwargs.get("familiarity_path") is not None
            else default_familiarity_path()
        )
        try:
            fam_mtime_ns = fam_file.stat().st_mtime_ns if fam_file.is_file() else 0
        except OSError:
            fam_mtime_ns = 0
        raw_macs = kwargs.get("active_lan_macs")
        mac_sig = tuple(sorted(raw_macs)) if raw_macs else ()
        ctx = (
            kwargs.get("active_scene"),
            kwargs.get("active_ssid"),
            kwargs.get("active_subnet"),
            mac_sig,
            fam_mtime_ns,
        )
        if (
            self._cached is not None
            and self._cached_at is not None
            and self._cached_ctx == ctx
            and (now_m - self._cached_at) < self._ttl_s
        ):
            return self._cached
        summary = compact_weekly_summary(build_weekly_report(**kwargs))
        self._cached = summary
        self._cached_ctx = ctx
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
