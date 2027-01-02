"""Runtime glue: build a sink from saved pairing, drive periodic flush,
and render the status chip.

Activation is opt-in by pairing: if no pairing-state file exists (or
``DITING_COMPANION=0``), :func:`build_sink` returns ``None`` and callers
stay completely inert — nothing is imported from the crypto stack and no
egress happens. So the hot TUI / monitor path pays nothing until the user
runs ``diting companion pair``.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..daemon_pool import run_daemon
from ..i18n import t
from ..paths import resolve_user_file

if TYPE_CHECKING:  # avoid importing the crypto stack at module load
    from .sink import CompanionSink

FLUSH_INTERVAL_S = 3.0
# Consecutive fully-failed flushes before the chip names the outage —
# ~9 s at the flush interval, so a transient blip never flashes it.
UNREACHABLE_AFTER_FAILURES = 3
# Envelopes sent per flush. Bounds the per-call blocking time on a slow link
# so a large backlog drains incrementally across periodic cycles instead of
# one all-or-nothing burst that blocks the flush thread for minutes.
DEFAULT_FLUSH_BATCH = 50


def _state_path_if_paired(state_path: Path | None) -> Path | None:
    """Resolve the pairing-state path and return it only if the file
    exists — a cheap check that avoids importing the crypto stack (and
    pynacl) on the common unpaired path."""
    if os.environ.get("DITING_COMPANION") == "0":
        return None
    if state_path is not None:
        path = state_path
    else:
        path = resolve_user_file(
            "diting-companion.json", env_var="DITING_COMPANION_STATE",
        )
    return path if path.exists() else None


def build_sink(state_path: Path | None = None) -> "CompanionSink | None":
    """Build a CompanionSink from saved pairing, or None if not paired."""
    path = _state_path_if_paired(state_path)
    if path is None:
        return None
    # Heavy imports happen only when actually paired.
    from .. import scene as _scene_mod
    from ..notify_prefs import NotificationPrefsStore
    from .push_policy import PushPolicy
    from .relay_client import RelayClient
    from .sink import CompanionSink
    from .state import load_state

    st = load_state(path)
    if st is None:
        return None
    client = RelayClient(st.relay_url, st.channel, st.relay_token())
    policy = PushPolicy(
        prefs=NotificationPrefsStore(),
        scene_provider=_scene_mod.get_scene,
    )
    return CompanionSink(st, client, policy, state_path=path)


def _sink_unpaired(sink: Any) -> bool:
    """Return True if ``sink`` has been unpaired on disk or rejected (401/403)."""
    checker = getattr(sink, "is_unpaired", None)
    if callable(checker) and checker():
        return True
    client = getattr(sink, "client", None)
    return bool(getattr(client, "auth_rejected", False))


async def flush_loop(sink: "CompanionSink", *, interval: float = FLUSH_INTERVAL_S) -> None:
    """Periodically drain the relay queue off the event loop. On cancel,
    make a best-effort final drain so a clean shutdown isn't lossy. Exits
    gracefully if pairing is revoked (HTTP 401/403) or removed on disk."""
    def _flush_slice():
        try:
            return sink.flush(DEFAULT_FLUSH_BATCH, deadline_s=4.0)
        except TypeError:
            return sink.flush(DEFAULT_FLUSH_BATCH)

    try:
        while not _sink_unpaired(sink):
            await asyncio.sleep(interval)
            if _sink_unpaired(sink):
                return
            if sink.client.pending:
                await run_daemon(_flush_slice)
                if _sink_unpaired(sink):
                    return
    except asyncio.CancelledError:
        if sink.client.pending and not _sink_unpaired(sink):
            try:
                # Best-effort, time-bounded: a clean quit never hangs the
                # shutdown draining a deep backlog over a slow/dead link.
                await asyncio.wait_for(
                    run_daemon(sink.flush, DEFAULT_FLUSH_BATCH),
                    timeout=1.0,
                )
            except Exception:
                pass
        raise


# The command loop ticks ~1 s for commands + liveness; frames stream on
# their own pump thread, not this tick.
CAMERA_POLL_INTERVAL_S = 1.0

# Preview stream defaults — a moderate size + ~4 fps keep relay/bandwidth
# reasonable while the camera-open-once stream stays smooth.
CAMERA_STREAM_INTERVAL_S = 0.25
CAMERA_STREAM_WIDTH = 960
CAMERA_STREAM_HEIGHT = 540
CAMERA_STREAM_QUALITY = 0.5


def _default_open_stream(
    *,
    interval_s: float | None = None,
    width: int | None = None,
    height: int | None = None,
    quality: float | None = None,
):
    """Open the helper's live `camstream`, or None when the helper is
    missing/old or the camera is denied. Imported lazily so the crypto/helper
    stack stays off the unpaired path."""
    from .. import _helper

    binary = _helper.find_helper()
    if not binary:
        return None
    try:
        return _helper.camstream(
            binary,
            interval=CAMERA_STREAM_INTERVAL_S if interval_s is None else interval_s,
            width=CAMERA_STREAM_WIDTH if width is None else width,
            height=CAMERA_STREAM_HEIGHT if height is None else height,
            quality=CAMERA_STREAM_QUALITY if quality is None else quality,
        )
    except OSError:
        return None


def delete_remote_channel(state) -> bool:
    """Best-effort DELETE /v1/channel/{id} for ``state`` on unpair / re-pair."""
    if state is None:
        return False
    from .relay_client import RelayClient

    try:
        client = RelayClient(state.relay_url, state.channel, state.relay_token())
        return client.delete_channel()
    except Exception:
        return False


def enable_camera(state_path=None):
    """Grant + enable the remote camera in the FOREGROUND: run one helper
    `camsnap`, which surfaces the macOS camera prompt where the user can
    approve it (a background daemon can't), and only flip the flag on if the
    grant resolves. Returns ``(ok, status, frame)``; ``status`` is one of
    ``ok`` / ``not_paired`` / ``no_helper`` / ``unsupported`` / ``denied`` /
    ``restricted`` / ``not_determined`` / ``error``. Shared by the CLI and
    the TUI so the grant flow is identical from either surface."""
    from .. import _helper
    from .state import load_state

    st = load_state(state_path)
    if st is None:
        return False, "not_paired", None
    binary = _helper.find_helper()
    if not binary:
        return False, "no_helper", None
    # Match Swift's 30 s Camera TCC dialog wait + 6 s capture warmup + overhead.
    frame, status = _helper.camsnap(binary, timeout=38.0)
    if status != "ok" or frame is None:
        return False, status, None
    # Re-read pairing state after the foreground prompt so an external unpair
    # or re-pair during the prompt is never overwritten or resurrected.
    latest = load_state(state_path)
    if latest is None or latest.channel != st.channel:
        return False, "not_paired", None
    latest.camera_enabled = True
    latest.save(state_path)
    return True, "ok", frame


def disable_camera(state_path=None) -> bool:
    """Turn the remote camera capability off. Returns False if not paired."""
    from .state import load_state

    st = load_state(state_path)
    if st is None:
        return False
    st.camera_enabled = False
    st.save(state_path)
    return True


# Clamp mobile-supplied mute durations to [60s, 30d] so a typo can't mute forever.
_MIN_MUTE_S = 60.0
_MAX_MUTE_S = 30.0 * 86400.0
_DEFAULT_MUTE_S = 24.0 * 3600.0
FEEDBACK_POLL_INTERVAL_S = 5.0


def apply_feedback_command(
    cmd: dict[str, Any],
    *,
    familiarity: Any,
    now=None,
) -> bool:
    """Apply a validated mobile feedback command (``familiarity.trust`` or
    ``alert.mute``) to ``familiarity`` and flush it to disk. Returns True
    when state changed."""
    if familiarity is None or not isinstance(cmd, dict):
        return False
    name = cmd.get("cmd")
    args = cmd.get("args")
    if not isinstance(args, dict):
        return False
    if name == "familiarity.trust":
        key = args.get("key")
        if not isinstance(key, str) or not key.strip():
            return False
        kind = args.get("kind")
        familiarity.mark_trusted(
            key.strip(),
            kind=kind if isinstance(kind, str) and kind else None,
            now=now,
        )
        familiarity.flush(now)
        return True
    if name == "alert.mute":
        code = args.get("code") or args.get("target")
        if not isinstance(code, str) or not code.strip():
            return False
        clean_code = code.strip()
        raw_dur = args.get("duration_s", _DEFAULT_MUTE_S)
        try:
            dur = float(raw_dur)
        except (TypeError, ValueError):
            dur = _DEFAULT_MUTE_S
        if dur <= 0:
            changed_prefixed = familiarity.unmute(f"alert:{clean_code}")
            changed_bare = familiarity.unmute(clean_code)
            if changed_prefixed or changed_bare:
                familiarity.flush(now)
            return changed_prefixed or changed_bare
        dur = max(_MIN_MUTE_S, min(_MAX_MUTE_S, dur))
        familiarity.mute(f"alert:{clean_code}", duration_s=dur, now=now)
        familiarity.flush(now)
        return True
    return False


def build_desktop_status_payload(
    *,
    online: bool = True,
    link_state: str = "unknown",
    scene: str = "home",
    lan_count: int = 0,
    ble_count: int = 0,
    camera_enabled: bool = False,
    ssid: str | None = None,
    bssid: str | None = None,
    rssi_dbm: int | None = None,
    gateway_rtt_ms: float | None = None,
    wan_rtt_ms: float | None = None,
    wan_loss_pct: float | None = None,
    hostname: str | None = None,
    daemon_active: bool | None = None,
    recent_outages: int | None = None,
    weekly_summary: dict[str, Any] | None = None,
    notification_prefs: dict[str, Any] | None = None,
    now=None,
) -> dict[str, Any]:
    """Build a protocol-v4 silent ``desktop_status`` telemetry payload."""
    from datetime import datetime as _dt

    ts = (now or _dt.now().astimezone()).astimezone().isoformat()
    state_val = link_state if link_state in ("associated", "disassociated", "unknown") else "unknown"
    payload: dict[str, Any] = {
        "ts": ts,
        "type": "desktop_status",
        "online": bool(online),
        "link_state": state_val,
        "scene": str(scene or "home"),
        "lan_count": max(0, int(lan_count)),
        "ble_count": max(0, int(ble_count)),
        "camera_enabled": bool(camera_enabled),
    }
    if ssid:
        payload["ssid"] = str(ssid)
    if bssid:
        payload["bssid"] = str(bssid)
    if rssi_dbm is not None:
        payload["rssi_dbm"] = int(rssi_dbm)
    if gateway_rtt_ms is not None:
        payload["gateway_rtt_ms"] = round(float(gateway_rtt_ms), 2)
    if wan_rtt_ms is not None:
        payload["wan_rtt_ms"] = round(float(wan_rtt_ms), 2)
    if wan_loss_pct is not None:
        payload["wan_loss_pct"] = round(float(wan_loss_pct), 1)
    if hostname:
        payload["hostname"] = str(hostname)
    if daemon_active is not None:
        payload["daemon_active"] = bool(daemon_active)
    if recent_outages is not None:
        payload["recent_outages"] = max(0, int(recent_outages))
    if isinstance(weekly_summary, dict):
        payload["weekly_summary"] = weekly_summary
    if isinstance(notification_prefs, dict):
        payload["notification_prefs"] = notification_prefs
    from .protocol.events_schema import validate_event

    validate_event(payload)
    return payload


class DesktopStatusThrottle:
    """Emit ``desktop_status`` immediately on structural changes, and at most
    every ``steady_interval_s`` (default 300s) when steady."""

    def __init__(
        self,
        *,
        steady_interval_s: float = 300.0,
        min_change_gap_s: float = 5.0,
        ble_delta_threshold: int = 5,
        monotonic=time.monotonic,
    ) -> None:
        self._steady_interval = float(steady_interval_s)
        self._min_change_gap = float(min_change_gap_s)
        self._ble_delta_threshold = max(1, int(ble_delta_threshold))
        self._monotonic = monotonic
        self._last_sent_at: float | None = None
        self._last_sig: tuple[Any, ...] | None = None
        self._last_ble_count: int = 0

    def reset(self) -> None:
        self._last_sent_at = None
        self._last_sig = None

    def should_emit(self, payload: dict[str, Any]) -> bool:
        now = self._monotonic()
        weekly = payload.get("weekly_summary")
        weekly_grade = (
            weekly.get("grade") if isinstance(weekly, dict) else None
        )
        nprefs = payload.get("notification_prefs")
        nprefs_sig = (
            (
                nprefs.get("mode"),
                nprefs.get("snoozed"),
                nprefs.get("cooldown_s"),
                bool(nprefs.get("desktop_banners")),
                bool(nprefs.get("mobile_push")),
            )
            if isinstance(nprefs, dict)
            else None
        )
        sig = (
            payload.get("online"),
            payload.get("link_state"),
            payload.get("scene"),
            payload.get("ssid"),
            payload.get("bssid"),
            payload.get("camera_enabled"),
            payload.get("gateway_rtt_ms") is not None,
            payload.get("wan_rtt_ms") is not None,
            weekly_grade,
            nprefs_sig,
            payload.get("lan_count"),
            payload.get("daemon_active"),
            payload.get("recent_outages"),
        )
        ble_count = int(payload.get("ble_count") or 0)
        if self._last_sent_at is None or self._last_sig is None:
            self._last_sent_at = now
            self._last_sig = sig
            self._last_ble_count = ble_count
            return True
        elapsed = now - self._last_sent_at
        critical_changed = sig[:10] != self._last_sig[:10]
        other_changed = (
            sig != self._last_sig
            or abs(ble_count - self._last_ble_count) >= self._ble_delta_threshold
        )
        if (
            critical_changed
            or (other_changed and elapsed >= self._min_change_gap)
            or elapsed >= self._steady_interval
        ):
            self._last_sent_at = now
            self._last_sig = sig
            self._last_ble_count = ble_count
            return True
        return False


def build_command_ack_payload(
    *,
    cmd_id: str,
    cmd: str,
    ok: bool,
    message: str | None = None,
    detail: dict[str, Any] | None = None,
    now=None,
) -> dict[str, Any]:
    """Build a protocol-v4 silent ``command_ack`` payload."""
    from datetime import datetime as _dt

    ts = (now or _dt.now().astimezone()).astimezone().isoformat()
    payload: dict[str, Any] = {
        "ts": ts,
        "type": "command_ack",
        "cmd_id": str(cmd_id),
        "cmd": str(cmd),
        "ok": bool(ok),
    }
    if message:
        payload["message"] = str(message)
    if isinstance(detail, dict):
        payload["detail"] = detail
    from .protocol.events_schema import validate_event

    validate_event(payload)
    return payload


def build_checkup_result_payload(
    *,
    ok: bool,
    score: int,
    checks: list[dict[str, Any]],
    ssid: str | None = None,
    scene: str | None = None,
    summary: str | None = None,
    camera_findings: list[dict[str, Any]] | None = None,
    cmd_id: str | None = None,
    now=None,
) -> dict[str, Any]:
    """Build a protocol-v4 silent ``checkup_result`` payload."""
    from datetime import datetime as _dt

    ts = (now or _dt.now().astimezone()).astimezone().isoformat()
    payload: dict[str, Any] = {
        "ts": ts,
        "type": "checkup_result",
        "ok": bool(ok),
        "score": max(0, min(100, int(score))),
        "checks": [dict(c) for c in checks if isinstance(c, dict)],
    }
    if ssid:
        payload["ssid"] = str(ssid)
    if scene:
        payload["scene"] = str(scene)
    if summary:
        payload["summary"] = str(summary)
    if camera_findings is not None:
        payload["camera_findings"] = [
            dict(c) for c in camera_findings if isinstance(c, dict)
        ]
    if cmd_id:
        payload["cmd_id"] = str(cmd_id)
    from .protocol.events_schema import validate_event

    validate_event(payload)
    return payload


def run_remote_checkup_sync(
    cmd_id: str,
    *,
    ssid: str | None = None,
    scene: str | None = None,
    lan_hosts: list[Any] | None = None,
    wifi_aps: list[Any] | None = None,
    ble_devices: list[Any] | None = None,
) -> dict[str, Any]:
    """Execute a bounded room & router security checkup on a worker thread and
    return a schema-validated ``checkup_result`` payload."""
    from ..camera_checkup import run_room_checkup

    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=True,
            include_ble=True,
            include_gateway=True,
            lan_duration_s=4.0,
            ble_duration_s=2.5,
            lan_hosts=lan_hosts if lan_hosts else None,
            wifi_aps=wifi_aps if wifi_aps else None,
            ble_devices=ble_devices,
        )
    )
    gw = report.gateway_audit
    gw_findings = bool(gw is not None and gw.verdict == "findings")
    gw_detail = "gateway audit unavailable"
    if gw is not None:
        if gw.verdict == "clear":
            gw_detail = "no risky gateway ports, UPnP port forwards, or DNS hijack"
        elif gw.verdict == "findings":
            parts: list[str] = []
            if gw.risky_ports:
                parts.append(f"ports {','.join(str(p) for p in gw.risky_ports)}")
            if gw.upnp_mappings:
                parts.append(f"{len(gw.upnp_mappings)} UPnP rule(s)")
            if gw.nat_pmp_enabled:
                parts.append("NAT-PMP enabled")
            if gw.dns_nxdomain_hijacked:
                parts.append("DNS NXDOMAIN redirect")
            gw_detail = "; ".join(parts) or "gateway findings detected"

    checks = [
        {
            "id": "lan_cameras",
            "label": "LAN surveillance check",
            "status": "warn" if report.lan_findings else ("ok" if report.ports_probed else "info"),
            "findings_count": len(report.lan_findings),
            "scanned_count": report.lan_hosts_scanned,
            "probed": bool(report.ports_probed),
            "detail": f"{len(report.lan_findings)} camera finding(s) across {report.lan_hosts_scanned} LAN host(s)",
        },
        {
            "id": "wifi_spycams",
            "label": "Wi-Fi direct-AP check",
            "status": "warn" if report.wifi_findings else ("ok" if report.wifi_probed else "info"),
            "findings_count": len(report.wifi_findings),
            "scanned_count": report.wifi_aps_scanned,
            "probed": bool(report.wifi_probed),
            "detail": f"{len(report.wifi_findings)} suspicious AP(s) across {report.wifi_aps_scanned} BSSID(s)",
        },
        {
            "id": "ble_trackers",
            "label": "BLE tracker & camera check",
            "status": "warn" if report.ble_findings else ("ok" if report.ble_probed else "info"),
            "findings_count": len(report.ble_findings),
            "scanned_count": report.ble_devices_scanned,
            "probed": bool(report.ble_probed),
            "detail": f"{len(report.ble_findings)} BLE finding(s) across {report.ble_devices_scanned} device(s)",
        },
        {
            "id": "gateway_audit",
            "label": "Router & DNS security audit",
            "status": "warn" if gw_findings else ("ok" if (gw is not None and gw.verdict == "clear") else "info"),
            "verdict": gw.verdict if gw is not None else "unavailable",
            "risky_ports": [int(p) for p in gw.risky_ports] if gw is not None else [],
            "upnp_count": len(gw.upnp_mappings) if gw is not None else 0,
            "nat_pmp_enabled": bool(gw.nat_pmp_enabled) if gw is not None else False,
            "dns_hijacked": bool(gw.dns_nxdomain_hijacked) if gw is not None else False,
            "detail": gw_detail,
        },
    ]

    findings: list[dict[str, Any]] = []
    penalty = 0
    for lf in report.lan_findings:
        penalty += 25 if lf.confidence == "high" else 12
        findings.append({
            "kind": "lan",
            "target": lf.label or lf.vendor or lf.ip,
            "ip": lf.ip,
            "confidence": lf.confidence,
            "reasons": list(lf.reasons),
        })
    for wf in report.wifi_findings:
        penalty += 25 if wf.confidence == "high" else 12
        findings.append({
            "kind": "wifi",
            "target": wf.ssid or wf.bssid or "(hidden SSID)",
            "confidence": wf.confidence,
            "reasons": list(wf.reasons),
        })
    for bf in report.ble_findings:
        penalty += 20 if bf.confidence == "high" else 10
        findings.append({
            "kind": "ble",
            "target": bf.label or bf.vendor or bf.identifier,
            "confidence": bf.confidence,
            "reasons": list(bf.reasons),
        })
    if gw_findings and gw is not None:
        penalty += 15 * (
            (1 if gw.risky_ports else 0)
            + (1 if gw.upnp_mappings else 0)
            + (1 if gw.nat_pmp_enabled else 0)
            + (1 if gw.dns_nxdomain_hijacked else 0)
        )

    score = max(0, min(100, 100 - penalty))
    ok = report.verdict == "clear"
    total_findings = len(findings) + (1 if gw_findings else 0)
    summary = (
        f"All clear across {report.lan_hosts_scanned} LAN host(s), "
        f"{report.wifi_aps_scanned} AP(s), and {report.ble_devices_scanned} BLE device(s)."
        if ok and report.verdict != "unavailable"
        else (
            f"{total_findings} finding(s) detected during remote checkup."
            if total_findings > 0
            else "Checkup sensors unavailable on desktop."
        )
    )
    return build_checkup_result_payload(
        ok=ok,
        score=score,
        checks=checks,
        ssid=ssid,
        scene=scene,
        summary=summary,
        camera_findings=findings,
        cmd_id=cmd_id,
    )


def _nudge_flush(sink: Any) -> None:
    if sink is None:
        return
    flush = getattr(sink, "flush", None)
    if not callable(flush):
        return
    try:
        flush(16, deadline_s=2.0)
    except TypeError:
        try:
            flush(16)
        except TypeError:
            try:
                flush()
            except Exception:
                pass
        except Exception:
            pass
    except Exception:
        pass


def _emit_ack(
    sink: Any,
    *,
    cmd_id: str,
    cmd: str,
    ok: bool,
    message: str | None = None,
    detail: dict[str, Any] | None = None,
    now=None,
) -> dict[str, Any]:
    ack = build_command_ack_payload(
        cmd_id=cmd_id,
        cmd=cmd,
        ok=ok,
        message=message,
        detail=detail,
        now=now,
    )
    if sink is not None:
        offer_silent = getattr(sink, "offer_silent", None)
        if callable(offer_silent):
            offer_silent(ack)
        _nudge_flush(sink)
    return ack


def apply_control_command(
    cmd: dict[str, Any],
    *,
    familiarity: Any = None,
    sink: Any = None,
    active_subnet_provider: Any = None,
    on_lan_refresh: Any = None,
    on_lan_dirty: Any = None,
    on_checkup_run: Any = None,
    wol_sender: Any = None,
    port_scanner: Any = None,
    now=None,
) -> dict[str, Any]:
    """Execute a validated v4 mobile→desktop control/feedback command fail-closed
    and emit a silent ``command_ack`` via ``sink`` when provided.

    Returns the generated ``command_ack`` payload dict.
    """
    name = str(cmd.get("cmd") or "")
    cmd_id = str(cmd.get("cmd_id") or "unknown")
    args = cmd.get("args") if isinstance(cmd.get("args"), dict) else {}

    try:
        return _apply_control_command_inner(
            cmd,
            name=name,
            cmd_id=cmd_id,
            args=args,
            familiarity=familiarity,
            sink=sink,
            active_subnet_provider=active_subnet_provider,
            on_lan_refresh=on_lan_refresh,
            on_lan_dirty=on_lan_dirty,
            on_checkup_run=on_checkup_run,
            wol_sender=wol_sender,
            port_scanner=port_scanner,
            now=now,
        )
    except Exception as exc:  # noqa: BLE001 — always return a structured fail-closed ack
        return _emit_ack(
            sink,
            cmd_id=cmd_id,
            cmd=name,
            ok=False,
            message=str(exc),
            now=now,
        )


def _record_peer_from_sink(
    sink: Any,
    peer_info: Any,
    *,
    now=None,
) -> dict[str, Any] | None:
    if not isinstance(peer_info, dict):
        return None
    channel = getattr(sink, "channel", None)
    if not isinstance(channel, str) or not channel:
        st_obj = getattr(sink, "_state", None)
        channel = getattr(st_obj, "channel", None)
    state_path = getattr(sink, "_state_path", None)
    from .state import default_state_path, load_state, record_paired_peer

    eff_path = state_path if isinstance(state_path, Path) else default_state_path()
    if not isinstance(channel, str) or not channel:
        try:
            loaded = load_state(eff_path)
            channel = loaded.channel if loaded is not None else None
        except Exception:
            channel = None
    if not isinstance(channel, str) or not channel:
        return None
    try:
        return record_paired_peer(
            channel,
            peer_info,
            state_path=eff_path,
            now=now,
        )
    except Exception:
        return None


def _apply_control_command_inner(
    cmd: dict[str, Any],
    *,
    name: str,
    cmd_id: str,
    args: dict[str, Any],
    familiarity: Any,
    sink: Any,
    active_subnet_provider: Any,
    on_lan_refresh: Any,
    on_lan_dirty: Any,
    on_checkup_run: Any,
    wol_sender: Any,
    port_scanner: Any,
    now=None,
) -> dict[str, Any]:
    if isinstance(args.get("_client"), dict):
        _record_peer_from_sink(sink, args["_client"], now=now)

    if name == "companion.hello":
        rec = _record_peer_from_sink(sink, args, now=now)
        if rec is None:
            return _emit_ack(
                sink,
                cmd_id=cmd_id,
                cmd=name,
                ok=False,
                message="missing peer identity or pairing state",
                now=now,
            )
        return _emit_ack(
            sink,
            cmd_id=cmd_id,
            cmd=name,
            ok=True,
            message="peer registered",
            detail={"peer_id": rec["peer_id"]},
            now=now,
        )

    if name == "notifications.configure":
        from ..notify_prefs import NotificationPrefsStore

        store = NotificationPrefsStore()
        updated = store.update(args, now=now)
        if callable(on_lan_dirty):
            try:
                on_lan_dirty()
            except Exception:
                pass
        return _emit_ack(
            sink,
            cmd_id=cmd_id,
            cmd=name,
            ok=True,
            message="notification preferences updated",
            detail=updated,
            now=now,
        )

    if name in ("familiarity.trust", "alert.mute"):
        changed = apply_feedback_command(cmd, familiarity=familiarity, now=now)
        if changed and name == "familiarity.trust" and callable(on_lan_dirty):
            try:
                on_lan_dirty()
            except Exception:
                pass
        return _emit_ack(
            sink,
            cmd_id=cmd_id,
            cmd=name,
            ok=changed,
            message="applied" if changed else "no-op",
            now=now,
        )

    if name == "device.alias":
        if familiarity is None:
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message="familiarity store unavailable", now=now,
            )
        key = args.get("key")
        if not isinstance(key, str) or not key.strip():
            mac = args.get("mac")
            if isinstance(mac, str) and mac.strip():
                key = f"lan:{mac.strip().lower()}"
        if not isinstance(key, str) or not key.strip():
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message="missing device key or mac", now=now,
            )
        clean_key = key.strip()
        if "alias" in args:
            familiarity.set_alias(clean_key, args.get("alias"), now=now)
        if "trust_state" in args and args.get("trust_state") is not None:
            try:
                familiarity.set_trust_state(
                    clean_key, str(args["trust_state"]), now=now,
                )
            except ValueError as exc:
                return _emit_ack(
                    sink, cmd_id=cmd_id, cmd=name, ok=False,
                    message=str(exc), now=now,
                )
        familiarity.flush(now)
        if callable(on_lan_dirty):
            try:
                on_lan_dirty()
            except Exception:
                pass
        return _emit_ack(
            sink, cmd_id=cmd_id, cmd=name, ok=True,
            message="device metadata updated",
            detail={"key": clean_key},
            now=now,
        )

    if name == "lan.wol":
        from ..lan_actions import send_wol as _default_send_wol

        mac = args.get("mac")
        if not isinstance(mac, str) or not mac.strip():
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message="missing mac", now=now,
            )
        sender = wol_sender or _default_send_wol
        try:
            sender(mac.strip())
        except (ValueError, OSError) as exc:
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message=str(exc), now=now,
            )
        return _emit_ack(
            sink, cmd_id=cmd_id, cmd=name, ok=True,
            message="magic packet sent",
            detail={"mac": mac.strip().lower()},
            now=now,
        )

    if name == "lan.port_scan":
        from ..lan_actions import (
            is_ip_in_active_private_lan,
            scan_common_ports as _default_scan_ports,
        )

        target_ip = args.get("ip")
        allowed_subnet = (
            active_subnet_provider() if callable(active_subnet_provider) else None
        )
        if not isinstance(target_ip, str) or not is_ip_in_active_private_lan(
            target_ip, allowed_subnet,
        ):
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message="target ip outside active private LAN subnet",
                now=now,
            )
        try:
            if port_scanner is not None:
                found = port_scanner(target_ip.strip(), allowed_subnet)
            else:
                found = asyncio.run(
                    _default_scan_ports(
                        target_ip.strip(), allowed_subnet=allowed_subnet,
                    )
                )
        except (ValueError, OSError, RuntimeError) as exc:
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=False,
                message=str(exc), now=now,
            )
        ports_payload = [
            {"port": p.port, "service": p.service}
            if hasattr(p, "port")
            else dict(p)
            for p in found
        ]
        return _emit_ack(
            sink, cmd_id=cmd_id, cmd=name, ok=True,
            message=f"{len(ports_payload)} open port(s)",
            detail={"ip": target_ip.strip(), "open_ports": ports_payload},
            now=now,
        )

    if name == "lan.refresh":
        if callable(on_lan_refresh):
            try:
                on_lan_refresh()
            except Exception as exc:
                return _emit_ack(
                    sink, cmd_id=cmd_id, cmd=name, ok=False,
                    message=str(exc), now=now,
                )
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=True,
                message="lan refresh triggered", now=now,
            )
        return _emit_ack(
            sink, cmd_id=cmd_id, cmd=name, ok=False,
            message="lan refresh unavailable", now=now,
        )

    if name == "checkup.run":
        if callable(on_checkup_run):
            try:
                result = on_checkup_run(cmd_id)
                if isinstance(result, dict):
                    from .protocol.events_schema import validate_event

                    validate_event(result)
                    if sink is not None:
                        offer_silent = getattr(sink, "offer_silent", None)
                        if callable(offer_silent):
                            offer_silent(result)
            except Exception as exc:
                return _emit_ack(
                    sink, cmd_id=cmd_id, cmd=name, ok=False,
                    message=str(exc), now=now,
                )
            return _emit_ack(
                sink, cmd_id=cmd_id, cmd=name, ok=True,
                message="checkup completed", now=now,
            )
        return _emit_ack(
            sink, cmd_id=cmd_id, cmd=name, ok=False,
            message="checkup unavailable", now=now,
        )

    return _emit_ack(
        sink, cmd_id=cmd_id, cmd=name, ok=False,
        message=f"unsupported command: {name}", now=now,
    )


_SLOW_CONTROL_COMMANDS: frozenset[str] = frozenset(
    {"checkup.run", "lan.port_scan", "lan.wol"}
)


def make_feedback_handler(
    familiarity: Any,
    *,
    sink: Any = None,
    active_subnet_provider: Any = None,
    on_lan_refresh: Any = None,
    on_lan_dirty: Any = None,
    on_checkup_run: Any = None,
    async_slow_commands: bool = False,
):
    """Build an ``on_command`` callback that applies feedback & v4 remote
    control commands safely.

    Slow network/probe commands (`checkup.run`, `lan.port_scan`, `lan.wol`)
    dispatch onto a bounded 2-worker background thread pool with single-flight
    `checkup.run` deduplication when `async_slow_commands=True` so
    `command_poll_loop` always services `camera.stop` and `camera.keepalive`
    within milliseconds.
    """
    if (
        familiarity is None
        and sink is None
        and on_lan_refresh is None
        and on_lan_dirty is None
        and on_checkup_run is None
    ):
        return None

    from concurrent.futures import ThreadPoolExecutor

    pool: ThreadPoolExecutor | None = (
        ThreadPoolExecutor(max_workers=2, thread_name_prefix="diting-ctrl")
        if async_slow_commands
        else None
    )
    inflight_lock = threading.Lock()
    checkup_inflight = False

    def _run_one(cmd: dict[str, Any], *, is_checkup: bool = False) -> None:
        nonlocal checkup_inflight
        try:
            apply_control_command(
                cmd,
                familiarity=familiarity,
                sink=sink,
                active_subnet_provider=active_subnet_provider,
                on_lan_refresh=on_lan_refresh,
                on_lan_dirty=on_lan_dirty,
                on_checkup_run=on_checkup_run,
            )
        finally:
            if is_checkup:
                with inflight_lock:
                    checkup_inflight = False

    def _handle(cmd: dict[str, Any]) -> None:
        nonlocal checkup_inflight
        name = cmd.get("cmd") if isinstance(cmd, dict) else None
        if pool is not None and isinstance(name, str) and name in _SLOW_CONTROL_COMMANDS:
            is_checkup = name == "checkup.run"
            if is_checkup:
                with inflight_lock:
                    if checkup_inflight:
                        cmd_id = str(cmd.get("cmd_id") or "")
                        if cmd_id:
                            _emit_ack(
                                sink,
                                cmd_id=cmd_id,
                                cmd=name,
                                ok=False,
                                message="checkup already running",
                            )
                        return
                    checkup_inflight = True
            try:
                pool.submit(_run_one, dict(cmd), is_checkup=is_checkup)
                return
            except RuntimeError:
                if is_checkup:
                    with inflight_lock:
                        checkup_inflight = False
        _run_one(cmd, is_checkup=False)

    return _handle


def make_camera_driver(
    sink: "CompanionSink",
    *,
    open_stream=None,
    on_feedback=None,
):
    """Build a command/camera session driver for ``sink``, or None when both
    camera capability and feedback handling are disabled."""
    if not sink.camera_enabled and on_feedback is None:
        return None
    from .camera import CameraSessionDriver

    return CameraSessionDriver(
        sink,
        open_stream or _default_open_stream,
        on_command=on_feedback,
        camera_allowed=lambda: sink.camera_enabled,
    )


async def command_poll_loop(
    sink: "CompanionSink",
    *,
    open_stream=None,
    on_feedback=None,
    interval: float = CAMERA_POLL_INTERVAL_S,
    feedback_interval: float = FEEDBACK_POLL_INTERVAL_S,
    enable_ws: bool = True,
) -> None:
    """Drive remote-camera and mobile feedback commands off the event loop.

    When ``camera_enabled`` is True, polls at ``interval`` (~1 s). When
    ``camera_enabled`` is False, stops any active camera immediately and:
    - makes zero network requests if ``on_feedback`` is None, or
    - polls at ``feedback_interval`` (~5 s) for ``familiarity.trust`` /
      ``alert.mute`` while refusing ``camera.start``.

    When ``enable_ws`` is True and the relay client uses real network
    transport, also maintains a background WebSocket wake connection so
    incoming commands trigger an immediate drain (~100 ms) instead of
    waiting for the next poll tick.
    """
    from concurrent.futures import ThreadPoolExecutor
    import time as _time
    from .camera import CameraSessionDriver
    from .ws_client import WsSessionBridge, ws_wake_loop

    slow_pool: ThreadPoolExecutor | None = (
        ThreadPoolExecutor(max_workers=2, thread_name_prefix="diting-ctrl")
        if on_feedback is not None
        else None
    )
    inflight_lock = threading.Lock()
    checkup_inflight = False

    def _nonblocking_feedback(cmd: dict[str, Any]) -> None:
        nonlocal checkup_inflight
        if on_feedback is None:
            return
        name = cmd.get("cmd") if isinstance(cmd, dict) else None
        if (
            slow_pool is not None
            and isinstance(name, str)
            and name in _SLOW_CONTROL_COMMANDS
        ):
            is_checkup = name == "checkup.run"
            if is_checkup:
                with inflight_lock:
                    if checkup_inflight:
                        cmd_id = str(cmd.get("cmd_id") or "")
                        if cmd_id:
                            _emit_ack(
                                sink,
                                cmd_id=cmd_id,
                                cmd=name,
                                ok=False,
                                message="checkup already running",
                            )
                        return
                    checkup_inflight = True

            def _bg(c: dict[str, Any], flag: bool) -> None:
                nonlocal checkup_inflight
                try:
                    on_feedback(c)
                finally:
                    if flag:
                        with inflight_lock:
                            checkup_inflight = False

            try:
                slow_pool.submit(_bg, dict(cmd), is_checkup)
                return
            except RuntimeError:
                if is_checkup:
                    with inflight_lock:
                        checkup_inflight = False
        on_feedback(cmd)

    driver = CameraSessionDriver(
        sink,
        open_stream or _default_open_stream,
        on_command=_nonblocking_feedback if on_feedback is not None else None,
        camera_allowed=lambda: sink.camera_enabled,
    )
    wake_event = asyncio.Event()
    unpaired_event = asyncio.Event()
    ws_task: asyncio.Task[None] | None = None
    http_poll_task: asyncio.Task[None] | None = None
    ws_bridge: WsSessionBridge | None = None
    client = getattr(sink, "client", None)
    can_ws = (
        enable_ws
        and client is not None
        and getattr(client, "uses_default_transport", False)
        and (sink.camera_enabled or on_feedback is not None)
    )
    if can_ws:
        ws_bridge = WsSessionBridge()
        attach_bridge = getattr(sink, "attach_ws_bridge", None)
        if callable(attach_bridge):
            attach_bridge(ws_bridge)

        def _on_ws_msg(msg: dict[str, Any]) -> None:
            kind = msg.get("kind")
            if kind == "command":
                ingest = getattr(sink, "ingest_ws_command", None)
                env = msg.get("envelope")
                if callable(ingest) and isinstance(env, dict):
                    ingest(env)
                wake_event.set()
            elif kind == "unpair":
                mark = getattr(sink, "mark_unpaired", None)
                if callable(mark):
                    mark()
                unpaired_event.set()
                wake_event.set()

        def _on_ws_auth_error() -> None:
            mark = getattr(sink, "mark_unpaired", None)
            if callable(mark):
                mark()
            unpaired_event.set()
            wake_event.set()

        ws_task = asyncio.create_task(
            ws_wake_loop(
                client.ws_url("desktop"),
                client.auth_headers(),
                _on_ws_msg,
                on_auth_error=_on_ws_auth_error,
                bridge=ws_bridge,
            )
        )
        poll_http_fn = getattr(sink, "poll_http_commands", None)
        if callable(poll_http_fn):
            async def _http_fallback_loop() -> None:
                first_cycle = True
                while not unpaired_event.is_set() and not _sink_unpaired(sink):
                    if first_cycle:
                        first_cycle = False
                        delay = 0.2
                    elif ws_bridge is not None and ws_bridge.is_connected:
                        delay = 8.0
                    else:
                        refresh_fn = getattr(sink, "refresh_camera_enabled", None)
                        cam_on = refresh_fn() if callable(refresh_fn) else sink.camera_enabled
                        delay = max(1.0, interval) if cam_on else max(1.0, feedback_interval)
                    await asyncio.sleep(delay)
                    if unpaired_event.is_set() or _sink_unpaired(sink):
                        break
                    refresh_fn = getattr(sink, "refresh_camera_enabled", None)
                    cam_on = refresh_fn() if callable(refresh_fn) else sink.camera_enabled
                    if not cam_on and on_feedback is None:
                        continue
                    try:
                        added = await run_daemon(poll_http_fn)
                        if added:
                            wake_event.set()
                    except Exception:
                        pass

            http_poll_task = asyncio.create_task(_http_fallback_loop())

    def _tick_ws_only() -> None:
        driver.tick(ws_only=True)

    last_feedback_poll = 0.0
    try:
        while not unpaired_event.is_set() and not _sink_unpaired(sink):
            woke = False
            try:
                await asyncio.wait_for(wake_event.wait(), timeout=interval)
                wake_event.clear()
                woke = True
            except asyncio.TimeoutError:
                pass
            if unpaired_event.is_set() or _sink_unpaired(sink):
                break
            refresh = getattr(sink, "refresh_camera_enabled", None)
            enabled = refresh() if callable(refresh) else sink.camera_enabled
            if not enabled:
                if driver.active:
                    await run_daemon(driver.stop, "camera disabled")
                if on_feedback is None:
                    continue
                now_mono = _time.monotonic()
                if not woke and now_mono - last_feedback_poll < feedback_interval:
                    continue
                last_feedback_poll = now_mono
            if http_poll_task is not None:
                await run_daemon(_tick_ws_only)
            else:
                await run_daemon(driver.tick)
    finally:
        attach_bridge = getattr(sink, "attach_ws_bridge", None)
        if callable(attach_bridge):
            try:
                attach_bridge(None)
            except Exception:
                pass
        for bg_task in (http_poll_task, ws_task):
            if bg_task is not None:
                bg_task.cancel()
                try:
                    await asyncio.wait_for(bg_task, timeout=2.0)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                    pass
        try:
            await asyncio.wait_for(
                run_daemon(driver.stop, "daemon shutdown"),
                timeout=1.0,
            )
        except Exception:
            pass
        if slow_pool is not None:
            try:
                slow_pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass


def subtitle_chip(sink: "CompanionSink") -> str:
    """Short companion status for the TUI header subtitle."""
    if _sink_unpaired(sink):
        return t("companion: unpaired")
    c = sink.client
    if c.pending and c.dropped:
        chip = t("companion: {n} queued, {d} dropped", n=c.pending, d=c.dropped)
    elif c.pending:
        chip = t("companion: {n} queued", n=c.pending)
    elif c.dropped:
        return t("companion: {d} dropped", d=c.dropped)
    else:
        return t("companion: on")
    # A queued backlog reads very differently depending on whether delivery
    # is merely behind or failing outright — name a sustained outage.
    if c.consecutive_failures >= UNREACHABLE_AFTER_FAILURES:
        chip += t(" · relay unreachable")
    return chip
