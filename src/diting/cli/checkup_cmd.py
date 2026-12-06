"""Explicit room privacy / hidden-camera checkup CLI (``diting checkup``)."""

from __future__ import annotations

import asyncio
import json
import sys

from ..camera_checkup import CheckupReport, report_to_dict, run_room_checkup
from ..i18n import t
from .registry import _arg_value, _parse_duration_seconds, _render_help


def _print_report_human(report: CheckupReport) -> None:
    verdict_label = (
        t("FINDINGS") if report.verdict == "findings" else t("CLEAR")
    )
    print(
        t(
            "Room privacy checkup — Verdict: {verdict}",
            verdict=verdict_label,
        )
    )
    print(
        t(
            "  LAN hosts scanned: {lan} · ONVIF responders: {onvif} · Wi-Fi APs scanned: {wifi}",
            lan=report.lan_hosts_scanned,
            onvif=len(report.onvif_devices),
            wifi=report.wifi_aps_scanned,
        )
    )

    if report.lan_findings:
        print()
        print(t("LAN camera findings:"))
        for item in report.lan_findings:
            conf = t("HIGH") if item.confidence == "high" else t("MEDIUM")
            head = f"  [{conf}] {item.ip}"
            if item.label:
                head += f" ({item.label})"
            if item.mac:
                head += f" · {item.mac}"
            print(head)
            for reason in item.reasons:
                print(f"      - {reason}")

    if report.wifi_findings:
        print()
        print(t("Suspicious Wi-Fi APs:"))
        for item in report.wifi_findings:
            conf = t("HIGH") if item.confidence == "high" else t("MEDIUM")
            ssid = item.ssid or t("<hidden SSID>")
            rssi = f"{item.rssi_dbm} dBm" if item.rssi_dbm is not None else "n/a"
            ch = f"ch {item.channel}" if item.channel is not None else "ch ?"
            print(f"  [{conf}] {ssid} ({rssi}, {ch}) · {item.bssid or 'n/a'}")
            for reason in item.reasons:
                print(f"      - {reason}")

    if not report.lan_findings and not report.wifi_findings:
        print()
        print(t("  No networked cameras or suspicious spy-camera APs detected."))

    if report.errors:
        print()
        print(t("Notes:"))
        for err in report.errors:
            print(f"  - {err}")

    print()
    print(
        t(
            "Reminder: offline SD-card or cellular cameras do not appear on LAN/Wi-Fi scans; inspect mirrors, smoke detectors, adapters, and clocks visually or with diting-mobile's optical assistant."
        )
    )


def _usage_error(msg: str, *, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps({"error": msg, "code": 2}, ensure_ascii=False), file=sys.stderr)
    else:
        print(msg, file=sys.stderr)
    sys.exit(2)


def _run_checkup(args: list[str] | None = None) -> None:
    rest = list(args or [])
    if "--help" in rest or "-h" in rest:
        print(_render_help("checkup"), end="")
        return

    json_mode = "--json" in rest
    include_ports = True
    include_wifi = True
    duration_s = 20.0

    # Catch trailing `--duration` missing its value before `_arg_value` pops it.
    if rest and rest[-1] == "--duration":
        _usage_error(
            t("checkup: invalid --duration {val!r}", val=""),
            json_mode=json_mode,
        )

    raw_dur = _arg_value(rest, "--duration")
    if raw_dur is not None:
        try:
            duration_s = _parse_duration_seconds(raw_dur)
        except ValueError:
            _usage_error(
                t("checkup: invalid --duration {val!r}", val=raw_dur),
                json_mode=json_mode,
            )
        if duration_s <= 0:
            _usage_error(
                t("checkup: --duration must be positive"),
                json_mode=json_mode,
            )

    for token in rest:
        if token == "--json":
            json_mode = True
        elif token == "--no-ports":
            include_ports = False
        elif token == "--no-wifi":
            include_wifi = False
        else:
            _usage_error(
                t("checkup: unknown option {opt!r}", opt=token),
                json_mode=json_mode,
            )

    report = asyncio.run(
        run_room_checkup(
            include_wifi=include_wifi,
            include_ports=include_ports,
            lan_duration_s=duration_s,
        )
    )

    if json_mode:
        print(json.dumps(report_to_dict(report), ensure_ascii=False))
    else:
        _print_report_human(report)

    # Exit 1 only when every requested sensor failed to collect anything.
    all_failed = (
        report.lan_hosts_scanned == 0
        and len(report.onvif_devices) == 0
        and (not include_wifi or report.wifi_aps_scanned == 0)
        and len(report.errors) > 0
    )
    if all_failed:
        sys.exit(1)
