"""Offline chronological event-log playback (``diting replay``)."""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..analysis.parsing import _parse_ts, parse_jsonl, sort_events_by_epoch
from ..i18n import t
from .registry import _emit_cli_error, _render_help

# Cap per-step wall-clock sleep so overnight idle gaps never stall playback.
_MAX_REPLAY_GAP_S = 2.0


def _newest_log_in_cwd() -> Path | None:
    matches = sorted(
        (p for p in Path(".").glob("diting-*.jsonl") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return matches[0] if matches else None


def _summarize_event(ev: dict[str, Any]) -> str:
    kind = str(ev.get("type") or "unknown")
    if kind == "link_state":
        state = ev.get("state") or "?"
        ssid = ev.get("ssid") or ""
        bssid = ev.get("bssid") or ""
        return f"{state} {ssid} ({bssid})".strip()
    if kind == "roam":
        return f"{ev.get('kind', 'roam')} {ev.get('previous_bssid') or '?'} -> {ev.get('new_bssid') or '?'}"
    if kind == "latency_spike":
        return f"target={ev.get('target', '?')} rtt={ev.get('rtt_ms', '?')}ms"
    if kind == "loss_burst":
        return f"target={ev.get('target', '?')} loss={ev.get('loss_pct', '?')}%"
    if kind == "rf_stir":
        return f"{ev.get('confidence', '?')} {ev.get('mode', '?')} sigma={ev.get('magnitude_db', '?')}dB"
    if kind == "link_sample":
        q = ev.get("quality") if isinstance(ev.get("quality"), dict) else {}
        parts: list[str] = []
        if q.get("rssi_dbm") is not None:
            parts.append(f"RSSI {q['rssi_dbm']} dBm")
        if q.get("snr_db") is not None:
            parts.append(f"SNR {q['snr_db']} dB")
        if q.get("channel") is not None:
            parts.append(f"ch {q['channel']}")
        if q.get("phy_mode"):
            parts.append(str(q["phy_mode"]))
        if q.get("tx_rate_mbps") is not None:
            parts.append(f"{q['tx_rate_mbps']} Mbps")
        if parts:
            return " · ".join(parts)
    if kind == "scan_summary":
        n = ev.get("neighbor_count")
        co = ev.get("co_channel_count")
        ch = ev.get("current_channel")
        parts = []
        if n is not None:
            parts.append(f"{n} APs")
        if co is not None:
            ch_part = f" (ch {ch})" if ch is not None else ""
            parts.append(f"{co} co-channel{ch_part}")
        if parts:
            return " · ".join(parts)
    if kind in ("ble_device_seen", "ble_device_left"):
        from ..ble import is_ephemeral_token_name

        raw_name = ev.get("name")
        if isinstance(raw_name, str) and is_ephemeral_token_name(raw_name):
            who = (
                ev.get("device_type")
                or ev.get("device_class")
                or ev.get("vendor")
                or t("(rotating ID)")
            )
        else:
            who = (
                raw_name
                or ev.get("device_type")
                or ev.get("device_class")
                or ev.get("vendor")
                or ev.get("identifier")
                or "?"
            )
        extra = f" ({ev['seen_for_seconds']}s)" if "seen_for_seconds" in ev else ""
        return f"{who}{extra}"
    if kind in ("lan_host_seen", "lan_host_left", "lan_host_dhcp_rotation"):
        who = ev.get("bonjour_name") or ev.get("hostname") or ev.get("vendor") or ev.get("mac") or "?"
        ip = ev.get("new_ip") or ev.get("ip") or ""
        return f"{who} {ip}".strip()
    if kind == "insight":
        return f"[{ev.get('severity', 'info')}] {ev.get('code', '?')}"
    if kind == "session_meta":
        return f"scene={ev.get('scene', '?')} ({ev.get('scene_source', '?')})"
    return json.dumps({k: v for k, v in ev.items() if k not in ("ts", "type")}, ensure_ascii=False)


def _format_replay_line(ev: dict[str, Any]) -> str:
    ts = _parse_ts(ev.get("ts", ""))
    stamp = ts.strftime("%H:%M:%S") if ts is not None else "??:??:??"
    kind = str(ev.get("type") or "unknown")
    return f"{stamp}  [{kind}]  {_summarize_event(ev)}"


def _run_replay(args: list[str]) -> None:
    if "--help" in args or "-h" in args:
        print(_render_help("replay"), end="")
        return

    json_mode = "--json" in args
    no_delay = False
    speed: float = 0.0
    type_filter: set[str] | None = None
    limit: int | None = None
    paths: list[str] = []

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            json_mode = True
            i += 1
        elif a == "--no-delay":
            no_delay = True
            i += 1
        elif a == "--speed":
            if i + 1 >= len(args):
                _emit_cli_error(t("replay: --speed requires a non-negative number"), json_mode=json_mode, code=2)
                sys.exit(2)
            try:
                speed = float(args[i + 1])
                if not math.isfinite(speed) or speed < 0:
                    raise ValueError("negative or non-finite")
            except ValueError:
                _emit_cli_error(t("replay: invalid --speed {val!r}", val=args[i + 1]), json_mode=json_mode, code=2)
                sys.exit(2)
            i += 2
        elif a.startswith("--speed="):
            raw = a.split("=", 1)[1]
            try:
                speed = float(raw)
                if not math.isfinite(speed) or speed < 0:
                    raise ValueError("negative or non-finite")
            except ValueError:
                _emit_cli_error(t("replay: invalid --speed {val!r}", val=raw), json_mode=json_mode, code=2)
                sys.exit(2)
            i += 1
        elif a == "--type":
            if i + 1 >= len(args):
                _emit_cli_error(t("replay: --type requires a comma-separated list"), json_mode=json_mode, code=2)
                sys.exit(2)
            type_filter = {tok.strip() for tok in args[i + 1].split(",") if tok.strip()}
            i += 2
        elif a.startswith("--type="):
            raw = a.split("=", 1)[1]
            type_filter = {tok.strip() for tok in raw.split(",") if tok.strip()}
            i += 1
        elif a == "--limit":
            if i + 1 >= len(args):
                _emit_cli_error(t("replay: --limit requires a positive integer"), json_mode=json_mode, code=2)
                sys.exit(2)
            try:
                limit = int(args[i + 1])
                if limit <= 0:
                    raise ValueError("non-positive")
            except ValueError:
                _emit_cli_error(t("replay: invalid --limit {val!r}", val=args[i + 1]), json_mode=json_mode, code=2)
                sys.exit(2)
            i += 2
        elif a.startswith("--limit="):
            raw = a.split("=", 1)[1]
            try:
                limit = int(raw)
                if limit <= 0:
                    raise ValueError("non-positive")
            except ValueError:
                _emit_cli_error(t("replay: invalid --limit {val!r}", val=raw), json_mode=json_mode, code=2)
                sys.exit(2)
            i += 1
        elif a.startswith("-"):
            _emit_cli_error(t("replay: unknown option {opt!r}", opt=a), json_mode=json_mode, code=2)
            sys.exit(2)
        else:
            paths.append(a)
            i += 1

    if not paths:
        newest = _newest_log_in_cwd()
        if newest is None:
            _emit_cli_error(t("replay: no diting-*.jsonl found in current directory"), json_mode=json_mode, code=2)
            sys.exit(2)
        paths = [str(newest)]

    events: list[dict[str, Any]] = []
    for raw_path in paths:
        p = Path(raw_path).expanduser()
        if not p.is_file():
            _emit_cli_error(t("replay: file not found: {path}", path=raw_path), json_mode=json_mode, code=2)
            sys.exit(2)
        events.extend(parse_jsonl(p))

    events = sort_events_by_epoch(events)
    if type_filter is not None:
        events = [ev for ev in events if ev.get("type") in type_filter]
    if limit is not None:
        events = events[:limit]

    if not events and not json_mode:
        print(t("replay: no matching events to play."))
        return

    prev_ts: datetime | None = None
    for ev in events:
        cur_ts = _parse_ts(ev.get("ts", ""))
        if not no_delay and speed > 0 and prev_ts is not None and cur_ts is not None:
            delta_s = (cur_ts - prev_ts).total_seconds()
            if delta_s > 0:
                time.sleep(min(_MAX_REPLAY_GAP_S, delta_s / speed))
        prev_ts = cur_ts
        if json_mode:
            print(json.dumps(ev, ensure_ascii=False))
        else:
            print(_format_replay_line(ev))
