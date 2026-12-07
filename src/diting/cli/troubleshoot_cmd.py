"""Scenario-guided Wi-Fi troubleshooting (``diting troubleshoot <zoom|slow|roam>``)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from ..analysis.aggregators import analyze
from ..analysis.models import Report
from ..analysis.parsing import parse_jsonl, sort_events_by_epoch
from ..i18n import t
from ..models import Connection
from . import _backend
from .registry import _emit_cli_error, _render_help

VALID_SCENARIOS = ("zoom", "slow", "roam")

_SEVERITY_RANK = {"ok": 0, "warn": 1, "critical": 2}


def _verdict_from_checks(checks: list[dict[str, Any]]) -> str:
    worst = "ok"
    for chk in checks:
        sev = chk.get("status", "ok")
        if _SEVERITY_RANK.get(sev, 0) > _SEVERITY_RANK.get(worst, 0):
            worst = sev
    return worst


def diagnose_from_report(scenario: str, report: Report) -> dict[str, Any]:
    """Run focused diagnostic checks for ``scenario`` against an analyzed Report."""
    checks: list[dict[str, Any]] = []
    recommendations: list[str] = []

    cq = report.connection_quality
    nb = report.neighbors

    if report.total_events == 0:
        checks.append({
            "name": "telemetry",
            "status": "warn",
            "summary": "insufficient telemetry in log for this scenario",
        })
        recommendations.append(
            t("Capture a longer session with `diting stream --duration 5m --out cap.jsonl` and re-run troubleshoot.")
        )
        return {
            "scenario": scenario,
            "source": "log",
            "verdict": _verdict_from_checks(checks),
            "checks": checks,
            "recommendations": recommendations,
        }

    if scenario == "zoom":
        if report.loss_burst_count > 0:
            from ..analysis.heuristics import _scaled_loss_pct
            peak_pct = _scaled_loss_pct(report)
            checks.append({
                "name": "packet_loss",
                "status": "critical",
                "summary": f"{report.loss_burst_count} loss bursts (peak {peak_pct if peak_pct is not None else '?'}%)",
            })
            recommendations.append(
                t("Packet loss causes voice/video freezes: check gateway vs WAN target to isolate Wi-Fi vs ISP.")
            )
        else:
            checks.append({"name": "packet_loss", "status": "ok", "summary": "0 loss bursts"})

        if report.latency_spike_count >= 3:
            checks.append({
                "name": "latency_jitter",
                "status": "warn",
                "summary": f"{report.latency_spike_count} latency spikes (max {report.latency_spike_max_rtt or '?'} ms)",
            })
            recommendations.append(
                t("Frequent RTT spikes degrade real-time calls: move to 5/6 GHz or reduce background airtime load.")
            )
        else:
            checks.append({
                "name": "latency_jitter",
                "status": "ok",
                "summary": f"{report.latency_spike_count} latency spikes",
            })

        if report.disassociates > 0:
            checks.append({
                "name": "disassociations",
                "status": "critical",
                "summary": f"{report.disassociates} disassociations",
            })
            recommendations.append(
                t("Link drops will disconnect calls immediately: inspect AP signal edge and roam settings.")
            )
        else:
            checks.append({"name": "disassociations", "status": "ok", "summary": "0 disassociations"})

        if cq is not None and cq.snr_p50 is not None:
            if cq.snr_p50 < 20:
                checks.append({"name": "snr", "status": "warn", "summary": f"median SNR {cq.snr_p50} dB (< 20 dB)"})
                recommendations.append(
                    t("Low SNR (< 20 dB): move closer to the AP or eliminate physical obstructions.")
                )
            else:
                checks.append({"name": "snr", "status": "ok", "summary": f"median SNR {cq.snr_p50} dB"})

    elif scenario == "slow":
        if cq is not None:
            if cq.channel_band == "2.4 GHz":
                checks.append({"name": "band", "status": "warn", "summary": "connected on 2.4 GHz"})
                recommendations.append(
                    t("2.4 GHz is narrow and crowded: switch to a 5 GHz or 6 GHz SSID/band for higher throughput.")
                )
            elif cq.channel_band:
                checks.append({"name": "band", "status": "ok", "summary": f"connected on {cq.channel_band}"})

            if cq.snr_p50 is not None:
                status = "critical" if cq.snr_p50 < 15 else ("warn" if cq.snr_p50 < 22 else "ok")
                checks.append({"name": "snr", "status": status, "summary": f"median SNR {cq.snr_p50} dB"})
                if status != "ok":
                    recommendations.append(
                        t("Weak signal forces lower MCS rates: reposition closer to the AP or add a mesh node.")
                    )

            if cq.rssi_p50 is not None:
                status = "warn" if cq.rssi_p50 < -72 else "ok"
                checks.append({"name": "rssi", "status": status, "summary": f"median RSSI {cq.rssi_p50} dBm"})

        if nb is not None and nb.co_channel_count is not None:
            if nb.co_channel_count >= 5:
                checks.append({
                    "name": "co_channel_crowding",
                    "status": "warn",
                    "summary": f"{nb.co_channel_count} co-channel APs on ch {nb.current_channel}",
                })
                recommendations.append(
                    t("Heavy co-channel contention: move your AP to a cleaner channel (e.g. DFS or less-used 5 GHz channel).")
                )
            else:
                checks.append({
                    "name": "co_channel_crowding",
                    "status": "ok",
                    "summary": f"{nb.co_channel_count} co-channel APs",
                })

        if report.loss_burst_count > 0:
            checks.append({
                "name": "packet_loss",
                "status": "critical",
                "summary": f"{report.loss_burst_count} loss bursts",
            })
            recommendations.append(
                t("TCP retransmissions from packet loss collapse throughput: resolve gateway/WAN loss first.")
            )

    elif scenario == "roam":
        if report.disassociates >= 2:
            checks.append({
                "name": "disassociations",
                "status": "critical",
                "summary": f"{report.disassociates} disassociations",
            })
            recommendations.append(
                t("Repeated disassociations during handoff: enable 802.11k/v/r on your APs or check sticky-client thresholds.")
            )
        else:
            checks.append({"name": "disassociations", "status": "ok", "summary": f"{report.disassociates} disassociations"})

        if report.roams >= 5:
            ratio = report.band_switches / max(1, report.roams)
            if ratio > 0.7:
                checks.append({
                    "name": "band_ping_pong",
                    "status": "warn",
                    "summary": f"{report.band_switches}/{report.roams} roams were 2.4/5 GHz band switches",
                })
                recommendations.append(
                    t("Excessive band-steering ping-pong: split 2.4/5 GHz SSIDs or relax AP band-steering aggressiveness.")
                )
            else:
                checks.append({
                    "name": "inter_ap_roams",
                    "status": "warn",
                    "summary": f"{report.inter_ap_roams} inter-AP roams",
                })
                recommendations.append(
                    t("Frequent inter-AP ping-pong: lower overlapping AP TX power so cell boundaries are crisp.")
                )
        else:
            checks.append({"name": "roam_rate", "status": "ok", "summary": f"{report.roams} roams observed"})

        if cq is not None and cq.rssi_min is not None and cq.rssi_min < -78:
            checks.append({
                "name": "sticky_rssi_floor",
                "status": "warn",
                "summary": f"minimum RSSI dropped to {cq.rssi_min} dBm",
            })
            recommendations.append(
                t("Client held onto a weak AP (< -78 dBm): raise minimum basic rate or add coverage in this room.")
            )

    if not checks:
        checks.append({
            "name": "telemetry",
            "status": "warn",
            "summary": "insufficient telemetry in log for this scenario",
        })
        recommendations.append(
            t("Capture a longer session with `diting stream --duration 5m --out cap.jsonl` and re-run troubleshoot.")
        )

    return {
        "scenario": scenario,
        "source": "log",
        "verdict": _verdict_from_checks(checks),
        "checks": checks,
        "recommendations": recommendations,
    }


def diagnose_from_connection(scenario: str, conn: Connection | None) -> dict[str, Any]:
    """Run focused live diagnostic checks against a one-shot Connection snapshot."""
    checks: list[dict[str, Any]] = []
    recommendations: list[str] = []

    if conn is None:
        return {
            "scenario": scenario,
            "source": "live",
            "verdict": "critical",
            "checks": [{"name": "association", "status": "critical", "summary": "not associated to any Wi-Fi network"}],
            "recommendations": [t("Connect to a Wi-Fi network first, or pass `--log <file.jsonl>` to diagnose offline.")],
        }

    snr = (
        conn.rssi_dbm - conn.noise_dbm
        if (conn.rssi_dbm is not None and conn.noise_dbm is not None)
        else None
    )

    if conn.rssi_dbm is not None:
        if conn.rssi_dbm < -75:
            checks.append({"name": "rssi", "status": "critical", "summary": f"RSSI {conn.rssi_dbm} dBm (< -75 dBm)"})
            recommendations.append(t("Very weak RSSI: move closer to the AP or switch to a stronger nearby BSSID."))
        elif conn.rssi_dbm < -68:
            checks.append({"name": "rssi", "status": "warn", "summary": f"RSSI {conn.rssi_dbm} dBm"})
        else:
            checks.append({"name": "rssi", "status": "ok", "summary": f"RSSI {conn.rssi_dbm} dBm"})

    if snr is not None:
        if snr < 18:
            checks.append({"name": "snr", "status": "critical", "summary": f"SNR {snr} dB (< 18 dB)"})
            recommendations.append(t("Low SNR (< 20 dB): move closer to the AP or eliminate physical obstructions."))
        elif snr < 25:
            checks.append({"name": "snr", "status": "warn", "summary": f"SNR {snr} dB"})
        else:
            checks.append({"name": "snr", "status": "ok", "summary": f"SNR {snr} dB"})

    if scenario == "slow":
        if conn.channel_band == "2.4 GHz":
            checks.append({"name": "band", "status": "warn", "summary": "2.4 GHz band"})
            recommendations.append(
                t("2.4 GHz is narrow and crowded: switch to a 5 GHz or 6 GHz SSID/band for higher throughput.")
            )
        elif conn.channel_band:
            checks.append({"name": "band", "status": "ok", "summary": conn.channel_band})

        if conn.tx_rate_mbps is not None:
            if conn.tx_rate_mbps < 100:
                checks.append({"name": "tx_rate", "status": "warn", "summary": f"Tx Rate {conn.tx_rate_mbps} Mbps (< 100)"})
                recommendations.append(
                    t("Low negotiated PHY rate: check channel width (40/80 MHz) and signal quality.")
                )
            else:
                checks.append({"name": "tx_rate", "status": "ok", "summary": f"Tx Rate {conn.tx_rate_mbps} Mbps"})

        if conn.phy_mode and ("802.11n" in conn.phy_mode or "802.11g" in conn.phy_mode):
            checks.append({"name": "phy_mode", "status": "warn", "summary": f"legacy PHY {conn.phy_mode}"})
            recommendations.append(t("Legacy PHY mode limits throughput; prefer an 802.11ac/ax/be AP when available."))
    elif scenario in ("zoom", "roam"):
        if _verdict_from_checks(checks) == "ok" and not recommendations:
            recommendations.append(
                t("Live radio link looks healthy; capture 5 min during an issue (`diting stream --duration 5m --out cap.jsonl`) and re-run with `--log cap.jsonl`.")
            )

    return {
        "scenario": scenario,
        "source": "live",
        "verdict": _verdict_from_checks(checks),
        "checks": checks,
        "recommendations": recommendations,
    }


def _render_human(result: dict[str, Any]) -> str:
    verdict_badge = {
        "ok": t("OK"),
        "warn": t("WARN"),
        "critical": t("CRITICAL"),
    }.get(result["verdict"], result["verdict"].upper())
    lines = [
        t(
            "Troubleshoot [{scenario}] ({source}) — Verdict: {verdict}",
            scenario=result["scenario"],
            source=result["source"],
            verdict=verdict_badge,
        ),
        "",
        t("Checks:"),
    ]
    for chk in result["checks"]:
        mark = {"ok": "✓", "warn": "!", "critical": "✗"}.get(chk["status"], "·")
        lines.append(f"  {mark} {chk['name']}: {chk['summary']}")
    if result["recommendations"]:
        lines.append("")
        lines.append(t("Recommendations:"))
        for rec in result["recommendations"]:
            lines.append(f"  - {rec}")
    return "\n".join(lines) + "\n"


def _run_troubleshoot(args: list[str]) -> None:
    if not args or "--help" in args or "-h" in args:
        print(_render_help("troubleshoot"), end="")
        return

    json_mode = "--json" in args
    log_path: str | None = None
    scenario: str | None = None

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            json_mode = True
            i += 1
        elif a == "--log":
            if i + 1 >= len(args):
                _emit_cli_error(
                    t("troubleshoot: --log requires a file path"),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            log_path = args[i + 1]
            i += 2
        elif a.startswith("--log="):
            log_path = a.split("=", 1)[1]
            i += 1
        elif a.startswith("-"):
            _emit_cli_error(
                t("troubleshoot: unknown option {opt!r}", opt=a),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        elif scenario is None:
            scenario = a.lower()
            i += 1
        else:
            _emit_cli_error(
                t("troubleshoot: unexpected argument {arg!r}", arg=a),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    if scenario not in VALID_SCENARIOS:
        _emit_cli_error(
            t(
                "troubleshoot: unknown scenario {scenario!r} (expected zoom / slow / roam)",
                scenario=scenario or "",
            ),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    if log_path is not None:
        p = Path(log_path).expanduser()
        if not p.is_file():
            _emit_cli_error(
                t("troubleshoot: log file not found: {path}", path=log_path),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        events = sort_events_by_epoch(parse_jsonl(p))
        report = analyze(events, source_path=str(p))
        result = diagnose_from_report(scenario, report)
    else:
        backend = _backend.get_wifi_backend()()
        conn = backend.get_connection()
        result = diagnose_from_connection(scenario, conn)

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(_render_human(result), end="")
