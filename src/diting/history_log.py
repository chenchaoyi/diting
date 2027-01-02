"""Unified historical activity & outage timeline engine.

Merges recorded connectivity outages (``OutageStore``) with high-signal events
from ``~/.diting/logs/daemon-events.jsonl`` (and rotated ``.1`` files),
suppressing duplicate ``loss_burst`` events already covered by an outage window
and filtering ephemeral anonymous BLE pass-by noise.

Consumed by:
- ``diting history`` CLI subcommand (human, ``--markdown``, and ``--json``)
- ``diting.app`` Menu Bar inline **History & Outage Timeline** drawer
- ``DitingApp`` TUI startup ``EventRing`` pre-seeding
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ._watchdog import friendly_lan_device_name, friendly_target_label
from .environment import RFStirEvent
from .events import (
    Event,
    InsightEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LinkStateEvent,
    LossBurstEvent,
    NetworkChangeEvent,
)
from .i18n import t
from .insights import format_insight_summary
from .outage_log import OutageRecord, OutageStore
from .poller import RoamEvent
from .weekly_report import (
    _default_logs_dirs,
    _parse_iso_utc,
    _split_isolated_router_artifacts,
    default_familiarity_path,
)

VALID_HISTORY_CATEGORIES: tuple[str, ...] = (
    "all",
    "outages",
    "network",
    "devices",
    "security",
)

_MAX_HISTORY_TAIL_BYTES = 4 * 1024 * 1024


def _load_familiarity_labels(path: Path | None) -> dict[str, str]:
    """Build a best-effort ``mac -> human label`` lookup from ``diting-familiarity.json``."""
    target = path if path is not None else default_familiarity_path()
    if not target.is_file():
        return {}
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict):
        return {}
    records = doc.get("records") if isinstance(doc.get("records"), dict) else doc
    out: dict[str, str] = {}
    for key, raw in records.items():
        if not isinstance(key, str) or not key.startswith("lan:") or not isinstance(raw, dict):
            continue
        mac = key[4:].strip().lower()
        alias = raw.get("alias")
        label = raw.get("label")
        best = (
            alias.strip()
            if isinstance(alias, str) and alias.strip()
            else (label.strip() if isinstance(label, str) and label.strip() else "")
        )
        if mac and best:
            out[mac] = best
    return out


def _iter_recent_jsonl_dicts(
    logs_dirs: list[Path],
    *,
    cutoff_utc: datetime,
    ref_utc: datetime,
    max_tail_bytes: int = _MAX_HISTORY_TAIL_BYTES,
) -> list[tuple[datetime, dict[str, Any]]]:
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
        # Read rotated `.1` before active `.jsonl` for natural chronological order.
        ordered = sorted(
            entries,
            key=lambda p: (0 if ".jsonl." in p.name else 1, p.name),
        )
        for p in ordered:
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

    results: list[tuple[datetime, dict[str, Any]]] = []
    for p in candidates:
        try:
            size = p.stat().st_size
            with p.open("rb") as fh:
                if size > max_tail_bytes:
                    fh.seek(size - max_tail_bytes, os.SEEK_SET)
                    raw = fh.read()
                    nl = raw.find(b"\n")
                    raw = raw[nl + 1 :] if nl >= 0 else b""
                else:
                    raw = fh.read()
            text = raw.decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if not line or '"ts"' not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            dt_utc = _parse_iso_utc(obj.get("ts"))
            if dt_utc is None or dt_utc < cutoff_utc or dt_utc > (ref_utc + timedelta(seconds=30)):
                continue
            results.append((dt_utc, obj))
    results.sort(key=lambda pair: pair[0])
    return results


def _outage_to_history_entry(
    rec: OutageRecord,
    *,
    target_tz: Any,
) -> tuple[datetime, dict[str, Any]]:
    st_utc = _parse_iso_utc(rec.started_at) or datetime.now(timezone.utc)
    st_local = st_utc.astimezone(target_tz)
    en_utc = _parse_iso_utc(rec.ended_at)
    en_local = en_utc.astimezone(target_tz) if en_utc is not None else None
    dur = round(max(0.0, float(rec.duration_s)), 1)
    tgt = str(rec.target or "wan")

    if tgt == "router":
        title = t("Router gateway outage ({dur:.1f}s)", dur=dur)
        gw_hint = f" · {rec.gateway_ip}" if rec.gateway_ip else ""
        summary = t(
            "Local router gateway unresponsive · peak loss {loss:.0f}%{ctx}",
            loss=float(rec.peak_loss_pct),
            ctx=gw_hint or (f" · {rec.ssid}" if rec.ssid else ""),
        )
        todo = t(
            "Inspect router load/power or LAN DHCP stability if gateway drops repeat."
        )
    elif tgt == "wifi":
        title = t("Wi-Fi link drop ({dur:.1f}s)", dur=dur)
        ssid_hint = f" · {rec.ssid}" if rec.ssid else ""
        summary = t(
            "Wi-Fi disassociated from access point{ctx}",
            ctx=ssid_hint,
        )
        todo = t(
            "Check signal strength or reconnect closer to your Wi-Fi router if drops repeat."
        )
    else:
        title = t("ISP / WAN outage ({dur:.1f}s)", dur=dur)
        ssid_hint = f" · {rec.ssid}" if rec.ssid else ""
        summary = t(
            "Router reachable, upstream internet timed out · peak loss {loss:.0f}%{ctx}",
            loss=float(rec.peak_loss_pct),
            ctx=ssid_hint,
        )
        todo = t(
            "Check optical modem/ONT link or ISP upstream health; local Wi-Fi stayed up."
        )

    severity = "critical" if (dur >= 30.0 or tgt == "wifi") else "warn"
    entry: dict[str, Any] = {
        "id": f"outage:{rec.started_at}:{tgt}",
        "ts": st_local.isoformat(),
        "ended_at": en_local.isoformat() if en_local is not None else rec.ended_at,
        "category": "outages",
        "event_type": "outage",
        "severity": severity,
        "target": tgt,
        "duration_s": dur,
        "ssid": rec.ssid,
        "bssid": None,
        "gateway_ip": rec.gateway_ip,
        "title": title,
        "summary": summary,
        "todo": todo,
        "details": {
            "started_at": st_local.isoformat(),
            "ended_at": en_local.isoformat() if en_local is not None else rec.ended_at,
            "duration_s": dur,
            "target": tgt,
            "cause": rec.cause,
            "peak_loss_pct": round(float(rec.peak_loss_pct), 1),
            "ssid": rec.ssid,
            "gateway_ip": rec.gateway_ip,
            "target_ip": rec.target_ip,
        },
    }
    return st_utc, entry


def _jsonl_event_to_history_entry(
    dt_utc: datetime,
    ev: dict[str, Any],
    *,
    target_tz: Any,
    fam_labels: dict[str, str],
    include_spikes: bool = False,
) -> dict[str, Any] | None:
    from .ble import is_ephemeral_token_name

    ev_type = str(ev.get("type") or "")
    ts_local = dt_utc.astimezone(target_tz).isoformat()

    if ev_type == "link_state":
        state = str(ev.get("state") or "")
        ssid = ev.get("ssid") if isinstance(ev.get("ssid"), str) else None
        bssid = ev.get("bssid") if isinstance(ev.get("bssid"), str) else None
        if state == "associated":
            title = t("Wi-Fi connected to {ssid}", ssid=ssid or t("(hidden SSID)"))
            summary = f"BSSID {bssid}" if bssid else t("Link associated")
            sev = "info"
        else:
            title = t("Wi-Fi disconnected")
            summary = (
                t("Left {ssid}", ssid=ssid)
                if ssid
                else t("Interface disassociated")
            )
            sev = "warn"
        return {
            "id": f"ev:{ev.get('ts')}:link_state:{state}",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": sev,
            "ssid": ssid,
            "bssid": bssid,
            "title": title,
            "summary": summary,
            "todo": None,
            "details": {
                "state": state,
                "ssid": ssid,
                "bssid": bssid,
            },
        }

    if ev_type == "network_change":
        prev_gw = ev.get("previous_router_ip")
        new_gw = ev.get("new_router_ip")
        prev_ssid = ev.get("previous_ssid")
        new_ssid = ev.get("new_ssid")
        title = t(
            "Network switched to {target}",
            target=new_ssid or new_gw or t("(new network)"),
        )
        summary = t(
            "Gateway {old} -> {new}",
            old=prev_gw or "—",
            new=new_gw or "—",
        )
        return {
            "id": f"ev:{ev.get('ts')}:network_change",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": "info",
            "ssid": new_ssid,
            "gateway_ip": new_gw,
            "title": title,
            "summary": summary,
            "todo": None,
            "details": {
                "previous_ssid": prev_ssid,
                "new_ssid": new_ssid,
                "previous_router_ip": prev_gw,
                "new_router_ip": new_gw,
            },
        }

    if ev_type == "roam":
        prev_b = ev.get("previous_bssid") or "?"
        new_b = ev.get("new_bssid") or "?"
        ch = ev.get("new_channel")
        rssi = ev.get("new_rssi_dbm")
        title = t("Wi-Fi roamed to AP {bssid}", bssid=str(new_b))
        parts = [f"{prev_b} -> {new_b}"]
        if ch is not None:
            parts.append(f"ch {ch}")
        if rssi is not None:
            parts.append(f"{rssi} dBm")
        return {
            "id": f"ev:{ev.get('ts')}:roam:{new_b}",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": "info",
            "bssid": str(new_b),
            "title": title,
            "summary": " · ".join(parts),
            "todo": None,
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    if ev_type == "latency_spike":
        if not include_spikes:
            return None
        tgt = str(ev.get("target") or "wan")
        rtt = float(ev.get("rtt_ms") or 0.0)
        loss = float(ev.get("loss_pct") or 0.0)
        ip = ev.get("target_ip")
        tgt_label = friendly_target_label(tgt)
        title = t("{target} latency spike ({rtt:.0f} ms)", target=tgt_label, rtt=rtt)
        summary = f"{tgt_label} · {t('loss')} {loss:.0f}%"
        return {
            "id": f"ev:{ev.get('ts')}:latency_spike:{tgt}",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": "warn" if rtt >= 350.0 else "info",
            "target": tgt,
            "ip": ip,
            "title": title,
            "summary": summary,
            "todo": t("If video calls stutter, pause large downloads or enable router QoS."),
            "details": {
                "target": tgt,
                "target_ip": ip,
                "rtt_ms": round(rtt, 1),
                "loss_pct": round(loss, 1),
            },
        }

    if ev_type == "loss_burst":
        tgt = str(ev.get("target") or "wan")
        loss = float(ev.get("loss_pct") or 0.0)
        ip = ev.get("target_ip")
        tgt_label = friendly_target_label(tgt)
        title = t("{target} packet loss burst ({loss:.0f}%)", target=tgt_label, loss=loss)
        summary = t("Packet loss spike observed on {target}", target=tgt_label)
        return {
            "id": f"ev:{ev.get('ts')}:loss_burst:{tgt}",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": "warn",
            "target": tgt,
            "ip": ip,
            "title": title,
            "summary": summary,
            "todo": t("Transient packet loss did not become a full outage; watch for recurrence."),
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    if ev_type == "rf_stir":
        if not include_spikes:
            return None
        conf = str(ev.get("confidence") or "")
        if conf != "high":
            return None
        loc = str(ev.get("location") or ev.get("bssid") or "?")
        mag = float(ev.get("magnitude_db") or 0.0)
        title = t("RF motion disturbance near {loc}", loc=loc)
        summary = f"+{mag:.1f} dB · {t('high confidence')}"
        return {
            "id": f"ev:{ev.get('ts')}:rf_stir:{loc}",
            "ts": ts_local,
            "category": "network",
            "event_type": ev_type,
            "severity": "info",
            "title": title,
            "summary": summary,
            "todo": None,
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    if ev_type in ("lan_host_seen", "lan_host_left", "lan_host_dhcp_rotation"):
        mac = str(ev.get("mac") or "").strip().lower()
        ip = str(ev.get("new_ip") or ev.get("ip") or "")
        fam_label = fam_labels.get(mac)
        merged_ev = dict(ev)
        if not merged_ev.get("alias") and fam_label:
            merged_ev["alias"] = fam_label
        raw_name = friendly_lan_device_name(merged_ev)
        fam_class = str(ev.get("familiarity") or "")
        if ev_type == "lan_host_seen":
            is_new = fam_class == "first_time" or fam_class in {"new"}
            if not is_new and not include_spikes:
                # Routine reconnects of already-known devices stay out of default
                # History so genuinely new arrivals and outages stand out clearly.
                return None
            title = (
                t("New LAN device joined: {name}", name=str(raw_name))
                if is_new
                else t("LAN device online: {name}", name=str(raw_name))
            )
            parts = [p for p in (ip, mac if mac != raw_name else None, ev.get("vendor")) if p]
            return {
                "id": f"ev:{ev.get('ts')}:lan_seen:{mac}",
                "ts": ts_local,
                "category": "devices",
                "event_type": ev_type,
                "severity": "warn" if is_new else "info",
                "ip": ip or None,
                "mac": mac or None,
                "title": title,
                "summary": " · ".join(str(p) for p in parts),
                "todo": (
                    t("Review and confirm or flag this device in Devices.")
                    if is_new
                    else None
                ),
                "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
            }
        if ev_type == "lan_host_left":
            dwell = float(ev.get("seen_for_seconds") or 0.0)
            if dwell < 60.0:
                return None
            title = t("LAN device went offline: {name}", name=str(raw_name))
            summary = f"{ip} · {mac}" if ip and mac else (ip or mac)
            return {
                "id": f"ev:{ev.get('ts')}:lan_left:{mac}",
                "ts": ts_local,
                "category": "devices",
                "event_type": ev_type,
                "severity": "info",
                "ip": ip or None,
                "mac": mac or None,
                "title": title,
                "summary": summary,
                "todo": None,
                "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
            }
        prev_ip = str(ev.get("previous_ip") or "?")
        title = t("LAN device IP changed: {name}", name=str(raw_name))
        summary = f"{prev_ip} -> {ip} · {mac}"
        return {
            "id": f"ev:{ev.get('ts')}:lan_dhcp:{mac}",
            "ts": ts_local,
            "category": "devices",
            "event_type": ev_type,
            "severity": "info",
            "ip": ip or None,
            "mac": mac or None,
            "title": title,
            "summary": summary,
            "todo": None,
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    if ev_type == "ble_device_seen":
        fam_ble = str(ev.get("familiarity") or "")
        if (fam_ble != "first_time" and fam_ble not in {"new"}) or ev.get("at_launch"):
            return None
        raw_name = ev.get("name")
        clean_name = (
            raw_name.strip()
            if isinstance(raw_name, str)
            and raw_name.strip()
            and not is_ephemeral_token_name(raw_name.strip())
            else None
        )
        dev_type = ev.get("device_type") if isinstance(ev.get("device_type"), str) else None
        dev_cls = ev.get("device_class") if isinstance(ev.get("device_class"), str) else None
        who = clean_name or dev_type or dev_cls
        if not who:
            return None
        vendor = ev.get("vendor") if isinstance(ev.get("vendor"), str) else None
        rssi = ev.get("rssi_dbm")
        parts = [p for p in (vendor, f"{rssi} dBm" if rssi is not None else None) if p]
        return {
            "id": f"ev:{ev.get('ts')}:ble_seen:{ev.get('identifier')}",
            "ts": ts_local,
            "category": "devices",
            "event_type": ev_type,
            "severity": "info",
            "title": t("New BLE device nearby: {name}", name=who),
            "summary": " · ".join(parts) if parts else "BLE",
            "todo": None,
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    if ev_type == "insight":
        code = str(ev.get("code") or "insight")
        sev_raw = str(ev.get("severity") or "info")
        detail = ev.get("detail") if isinstance(ev.get("detail"), dict) else {}
        if code in ("latency_without_loss", "band_steering") and not include_spikes:
            return None
        if code == "camera_session" and not include_spikes:
            return None
        human = format_insight_summary(code, detail)
        sev = "critical" if sev_raw == "critical" else ("warn" if sev_raw == "warn" else "info")
        threat_codes = {
            "evil_twin",
            "security_downgrade",
            "deauth_storm",
            "follows_you",
            "arp_spoof",
            "dns_hijack",
        }
        if code in threat_codes:
            cat_bucket = "security"
            trail_labels: list[str] = []
            if code == "follows_you" and isinstance(detail.get("places"), list):
                for p_item in detail["places"]:
                    if isinstance(p_item, dict):
                        lbl = str(p_item.get("ssid") or p_item.get("scene") or "").strip()
                        if lbl and (not trail_labels or trail_labels[-1] != lbl):
                            trail_labels.append(lbl)
            if trail_labels:
                summary = t("Places: {trail}", trail=" → ".join(trail_labels))
            else:
                summary = t("Wireless security warning — review nearby networks or trackers")
            todo = t("Run Privacy Checkup and verify your Wi-Fi or nearby Bluetooth devices.")
        elif code == "new_device_cluster":
            cat_bucket = "devices"
            summary = t("Multiple unfamiliar devices appeared on this network together")
            todo = t("Open Device Review to mark your own devices or inspect unknown hosts.")
        elif code == "camera_session":
            cat_bucket = "security"
            summary = t("Paired mobile remote-camera preview audit")
            todo = None
        else:
            cat_bucket = "network"
            summary = t("Network quality observation from recent link probes")
            todo = (
                t("Check router placement or ISP modem link if drops continue.")
                if sev in ("warn", "critical")
                else None
            )
        return {
            "id": f"ev:{ev.get('ts')}:insight:{code}",
            "ts": ts_local,
            "category": cat_bucket,
            "event_type": ev_type,
            "severity": sev,
            "title": human,
            "summary": summary,
            "todo": todo,
            "details": {
                "code": code,
                "severity": sev_raw,
                "detail": detail,
            },
        }

    if ev_type == "lan_active_probe_consented":
        ssid = ev.get("ssid") or t("(current network)")
        return {
            "id": f"ev:{ev.get('ts')}:probe_consent",
            "ts": ts_local,
            "category": "security",
            "event_type": ev_type,
            "severity": "info",
            "ssid": ev.get("ssid"),
            "title": t("One-shot active LAN discovery run on {ssid}", ssid=str(ssid)),
            "summary": t("User-consented active NBNS/SSDP/mDNS sweep"),
            "todo": None,
            "details": {k: v for k, v in ev.items() if k not in ("ts", "type")},
        }

    return None


def _matches_search(entry: dict[str, Any], needle: str) -> bool:
    haystacks = (
        entry.get("title"),
        entry.get("summary"),
        entry.get("todo"),
        entry.get("event_type"),
        entry.get("category"),
        entry.get("target"),
        entry.get("ssid"),
        entry.get("bssid"),
        entry.get("gateway_ip"),
        entry.get("ip"),
        entry.get("mac"),
    )
    for val in haystacks:
        if isinstance(val, str) and needle in val.lower():
            return True
    details = entry.get("details")
    if isinstance(details, dict):
        for val in details.values():
            if isinstance(val, str) and needle in val.lower():
                return True
    return False


def query_history(
    *,
    since_s: float = 86400.0,
    category: str = "all",
    search: str | None = None,
    limit: int = 100,
    now: datetime | None = None,
    outage_store: OutageStore | None = None,
    logs_dirs: list[Path] | None = None,
    familiarity_path: Path | None = None,
    include_raw_outages: bool = False,
    include_spikes: bool = False,
) -> dict[str, Any]:
    """Query unified historical activity & outage records newest-first."""
    cat = category.strip().lower() if isinstance(category, str) else "all"
    if cat not in VALID_HISTORY_CATEGORIES:
        raise ValueError(f"invalid history category: {category!r}")
    clean_since_s = max(60.0, float(since_s))
    clean_limit = max(1, min(500, int(limit)))
    ref_local = (
        datetime.now().astimezone()
        if now is None
        else (now.astimezone() if now.tzinfo is None else now)
    )
    target_tz = ref_local.tzinfo
    ref_utc = ref_local.astimezone(timezone.utc)
    cutoff_utc = ref_utc - timedelta(seconds=clean_since_s)
    days = clean_since_s / 86400.0

    store = outage_store if outage_store is not None else OutageStore()
    raw_outages = store.read_recent(days=days, now=ref_utc)
    if include_raw_outages:
        outages = raw_outages
        suppressed_windows: list[tuple[float, float]] = []
    else:
        outages, suppressed_windows = _split_isolated_router_artifacts(raw_outages)

    outage_windows: list[tuple[float, float]] = []
    dated_entries: list[tuple[datetime, dict[str, Any]]] = []
    for rec in outages:
        st_utc, entry = _outage_to_history_entry(rec, target_tz=target_tz)
        if st_utc < cutoff_utc:
            continue
        en_utc = _parse_iso_utc(rec.ended_at)
        end_epoch = (
            en_utc.timestamp()
            if en_utc is not None
            else st_utc.timestamp() + max(0.0, float(rec.duration_s))
        )
        outage_windows.append((st_utc.timestamp() - 5.0, end_epoch + 5.0))
        dated_entries.append((st_utc, entry))

    resolved_logs = logs_dirs if logs_dirs is not None else _default_logs_dirs()
    fam_labels = _load_familiarity_labels(familiarity_path)
    raw_events = _iter_recent_jsonl_dicts(
        resolved_logs,
        cutoff_utc=cutoff_utc,
        ref_utc=ref_utc,
    )
    for dt_utc, ev in raw_events:
        if ev.get("type") == "loss_burst":
            ev_epoch = dt_utc.timestamp()
            if any(ws <= ev_epoch <= we for ws, we in outage_windows):
                continue
            if ev.get("target") == "router" and any(
                ws <= ev_epoch <= we for ws, we in suppressed_windows
            ):
                continue
        entry = _jsonl_event_to_history_entry(
            dt_utc,
            ev,
            target_tz=target_tz,
            fam_labels=fam_labels,
            include_spikes=include_spikes,
        )
        if entry is not None:
            dated_entries.append((dt_utc, entry))

    # Sort newest-first.
    dated_entries.sort(key=lambda item: item[0], reverse=True)
    all_entries = [item[1] for item in dated_entries]

    clean_search = search.strip().lower() if isinstance(search, str) and search.strip() else None
    searched = (
        [e for e in all_entries if _matches_search(e, clean_search)]
        if clean_search
        else all_entries
    )

    counts: dict[str, int] = {
        "all": len(searched),
        "outages": 0,
        "network": 0,
        "devices": 0,
        "security": 0,
    }
    for e in searched:
        c = str(e.get("category") or "")
        if c in counts:
            counts[c] += 1

    filtered = (
        searched
        if cat == "all"
        else [e for e in searched if e.get("category") == cat]
    )

    return {
        "generated_at": ref_local.isoformat(),
        "since_s": clean_since_s,
        "category": cat,
        "search": search.strip() if isinstance(search, str) and search.strip() else None,
        "total_matched": len(filtered),
        "counts": counts,
        "entries": filtered[:clean_limit],
    }


def jsonl_dict_to_tui_event(
    ev: dict[str, Any],
    *,
    target_tz: Any = None,
) -> Event | None:
    """Convert a persisted high-signal JSONL event dict into a typed TUI
    :data:`Event` for startup ``EventRing`` pre-seeding."""
    dt_utc = _parse_iso_utc(ev.get("ts"))
    if dt_utc is None:
        return None
    ts = dt_utc.astimezone(target_tz) if target_tz is not None else dt_utc.astimezone()
    ev_type = ev.get("type")

    try:
        if ev_type == "link_state":
            state = str(ev.get("state") or "")
            if state not in ("associated", "disassociated"):
                return None
            return LinkStateEvent(
                timestamp=ts,
                state=state,
                bssid=ev.get("bssid") if isinstance(ev.get("bssid"), str) else None,
                ssid=ev.get("ssid") if isinstance(ev.get("ssid"), str) else None,
            )
        if ev_type == "network_change":
            return NetworkChangeEvent(
                timestamp=ts,
                previous_router_ip=(
                    ev.get("previous_router_ip")
                    if isinstance(ev.get("previous_router_ip"), str)
                    else None
                ),
                new_router_ip=(
                    ev.get("new_router_ip")
                    if isinstance(ev.get("new_router_ip"), str)
                    else None
                ),
                previous_ssid=(
                    ev.get("previous_ssid")
                    if isinstance(ev.get("previous_ssid"), str)
                    else None
                ),
                new_ssid=ev.get("new_ssid") if isinstance(ev.get("new_ssid"), str) else None,
                previous_bssid=(
                    ev.get("previous_bssid")
                    if isinstance(ev.get("previous_bssid"), str)
                    else None
                ),
                new_bssid=ev.get("new_bssid") if isinstance(ev.get("new_bssid"), str) else None,
            )
        if ev_type == "roam":
            return RoamEvent(
                timestamp=ts,
                previous_bssid=str(ev.get("previous_bssid") or ""),
                new_bssid=str(ev.get("new_bssid") or ""),
                previous_channel=(
                    int(ev["previous_channel"])
                    if isinstance(ev.get("previous_channel"), int)
                    else None
                ),
                new_channel=(
                    int(ev["new_channel"])
                    if isinstance(ev.get("new_channel"), int)
                    else None
                ),
                previous_rssi_dbm=(
                    int(ev["previous_rssi_dbm"])
                    if isinstance(ev.get("previous_rssi_dbm"), int)
                    else None
                ),
                new_rssi_dbm=(
                    int(ev["new_rssi_dbm"])
                    if isinstance(ev.get("new_rssi_dbm"), int)
                    else None
                ),
                ssid=ev.get("ssid") if isinstance(ev.get("ssid"), str) else None,
                kind=str(ev.get("kind") or "inter_ap"),
            )
        if ev_type == "latency_spike":
            return LatencySpikeEvent(
                timestamp=ts,
                target=str(ev.get("target") or "wan"),
                target_ip=str(ev.get("target_ip") or ""),
                rtt_ms=float(ev.get("rtt_ms") or 0.0),
                loss_pct=float(ev.get("loss_pct") or 0.0),
            )
        if ev_type == "loss_burst":
            return LossBurstEvent(
                timestamp=ts,
                target=str(ev.get("target") or "wan"),
                target_ip=str(ev.get("target_ip") or ""),
                loss_pct=float(ev.get("loss_pct") or 0.0),
                lost_in_window=int(ev.get("lost_in_window") or 3),
            )
        if ev_type == "rf_stir":
            if ev.get("confidence") != "high":
                return None
            return RFStirEvent(
                timestamp=ts,
                bssid=str(ev.get("bssid") or ""),
                location=str(ev.get("location") or ""),
                magnitude_db=float(ev.get("magnitude_db") or 0.0),
                duration_s=float(ev.get("duration_s") or 0.0),
                confidence=str(ev.get("confidence") or "high"),
                mode=str(ev.get("mode") or "co_located"),
            )
        if ev_type == "lan_host_seen":
            return LANHostSeenEvent(
                timestamp=ts,
                mac=str(ev.get("mac") or ""),
                ip=str(ev.get("ip") or ""),
                vendor=ev.get("vendor") if isinstance(ev.get("vendor"), str) else None,
                hostname=ev.get("hostname") if isinstance(ev.get("hostname"), str) else None,
                bonjour_name=(
                    ev.get("bonjour_name")
                    if isinstance(ev.get("bonjour_name"), str)
                    else None
                ),
                is_randomised_mac=bool(ev.get("is_randomised_mac", False)),
                familiarity=(
                    ev.get("familiarity")
                    if isinstance(ev.get("familiarity"), str)
                    else None
                ),
            )
        if ev_type == "lan_host_left":
            dwell = float(ev.get("seen_for_seconds") or 0.0)
            if dwell < 60.0:
                return None
            reach = ev.get("last_reachable_ago_seconds")
            return LANHostLeftEvent(
                timestamp=ts,
                mac=str(ev.get("mac") or ""),
                ip=str(ev.get("ip") or ""),
                vendor=ev.get("vendor") if isinstance(ev.get("vendor"), str) else None,
                hostname=ev.get("hostname") if isinstance(ev.get("hostname"), str) else None,
                bonjour_name=(
                    ev.get("bonjour_name")
                    if isinstance(ev.get("bonjour_name"), str)
                    else None
                ),
                is_randomised_mac=bool(ev.get("is_randomised_mac", False)),
                seen_for_seconds=dwell,
                last_reachable_ago_seconds=(
                    float(reach)
                    if isinstance(reach, (int, float)) and not isinstance(reach, bool)
                    else None
                ),
            )
        if ev_type == "lan_host_dhcp_rotation":
            return LANHostDHCPRotationEvent(
                timestamp=ts,
                mac=str(ev.get("mac") or ""),
                previous_ip=str(ev.get("previous_ip") or ""),
                new_ip=str(ev.get("new_ip") or ""),
                vendor=ev.get("vendor") if isinstance(ev.get("vendor"), str) else None,
                hostname=ev.get("hostname") if isinstance(ev.get("hostname"), str) else None,
                bonjour_name=(
                    ev.get("bonjour_name")
                    if isinstance(ev.get("bonjour_name"), str)
                    else None
                ),
            )
        if ev_type == "insight":
            return InsightEvent(
                timestamp=ts,
                code=str(ev.get("code") or "insight"),
                severity=str(ev.get("severity") or "info"),
                detail=ev.get("detail") if isinstance(ev.get("detail"), dict) else None,
            )
    except (TypeError, ValueError):
        return None
    return None


def load_recent_tui_seed_events(
    logs_dirs: list[Path] | None = None,
    *,
    since_s: float = 86400.0,
    max_events: int = 80,
    now: datetime | None = None,
) -> list[Event]:
    """Load recent high-signal events oldest->newest to pre-seed ``EventRing``."""
    ref_local = (
        datetime.now().astimezone()
        if now is None
        else (now.astimezone() if now.tzinfo is None else now)
    )
    ref_utc = ref_local.astimezone(timezone.utc)
    cutoff_utc = ref_utc - timedelta(seconds=max(60.0, float(since_s)))
    resolved_logs = logs_dirs if logs_dirs is not None else _default_logs_dirs()
    raw_pairs = _iter_recent_jsonl_dicts(
        resolved_logs,
        cutoff_utc=cutoff_utc,
        ref_utc=ref_utc,
        max_tail_bytes=1024 * 1024,
    )
    typed: list[Event] = []
    for _dt, raw in raw_pairs:
        ev = jsonl_dict_to_tui_event(raw, target_tz=ref_local.tzinfo)
        if ev is not None:
            typed.append(ev)
    if len(typed) > max_events:
        typed = typed[-max_events:]
    return typed


def _format_window_label(since_s: float) -> str:
    if since_s >= 86400.0 and (since_s % 86400.0) == 0:
        return f"{int(since_s // 86400)}d"
    if since_s >= 3600.0 and (since_s % 3600.0) == 0:
        return f"{int(since_s // 3600)}h"
    if since_s >= 60.0 and (since_s % 60.0) == 0:
        return f"{int(since_s // 60)}m"
    return f"{since_s:g}s"


def render_history_text(result: dict[str, Any]) -> str:
    win = _format_window_label(float(result.get("since_s") or 86400.0))
    counts = result.get("counts") or {}
    cat = str(result.get("category") or "all")
    entries = result.get("entries") or []
    lines: list[str] = [
        t(
            "Activity history (last {win}, filter={cat}): {shown}/{total} event(s) — outages {outages} · network {net} · devices {dev} · security {sec}",
            win=win,
            cat=t(cat),
            shown=len(entries),
            total=result.get("total_matched", len(entries)),
            outages=counts.get("outages", 0),
            net=counts.get("network", 0),
            dev=counts.get("devices", 0),
            sec=counts.get("security", 0),
        )
    ]
    if not entries:
        lines.append("  " + t("(no historical events in window)"))
        return "\n".join(lines)
    for e in entries:
        raw_ts = str(e.get("ts") or "")
        try:
            stamp = datetime.fromisoformat(raw_ts).strftime("%m-%d %H:%M:%S")
        except ValueError:
            stamp = raw_ts[:19]
        cat_tag = str(e.get("category") or "event").upper()
        title = str(e.get("title") or "")
        summary = str(e.get("summary") or "")
        tail = f" — {summary}" if summary else ""
        lines.append(f"  {stamp}  [{cat_tag:<8}]  {title}{tail}")
        todo = e.get("todo")
        if isinstance(todo, str) and todo:
            lines.append(f"                        -> {todo}")
    return "\n".join(lines)


def render_history_markdown(result: dict[str, Any]) -> str:
    win = _format_window_label(float(result.get("since_s") or 86400.0))
    counts = result.get("counts") or {}
    entries = result.get("entries") or []
    md: list[str] = [
        "# " + t("diting Activity & Outage History ({win})", win=win),
        "",
        f"- **{t('Outages')}**: `{counts.get('outages', 0)}` · "
        f"**{t('Network')}**: `{counts.get('network', 0)}` · "
        f"**{t('Devices')}**: `{counts.get('devices', 0)}` · "
        f"**{t('Security')}**: `{counts.get('security', 0)}`",
        "",
    ]
    if not entries:
        md.append(f"_({t('no historical events in window')})_")
        return "\n".join(md)
    for e in entries:
        raw_ts = str(e.get("ts") or "")
        try:
            stamp = datetime.fromisoformat(raw_ts).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            stamp = raw_ts
        cat_tag = str(e.get("category") or "event").upper()
        title = str(e.get("title") or "")
        summary = str(e.get("summary") or "")
        line = f"- `{stamp}` `[{cat_tag}]` **{title}**"
        if summary:
            line += f" — {summary}"
        md.append(line)
        todo = e.get("todo")
        if isinstance(todo, str) and todo:
            md.append(f"  - {t('Next step')}: {todo}")
    return "\n".join(md)
