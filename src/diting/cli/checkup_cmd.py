"""Explicit room privacy / hidden-camera checkup CLI (``diting checkup``)."""

from __future__ import annotations

import asyncio
import json
import re
import sys

from ..camera_checkup import CheckupReport, report_to_dict, run_room_checkup
from ..i18n import t
from .registry import _parse_duration_seconds, _pop_arg_value, _render_help

_RE_HIDDEN_CLOSE = re.compile(
    r"^hidden SSID at very close range \((-?\d+) dBm >= (-?\d+) dBm\)$"
)
_RE_SPYCAM_PATTERN = re.compile(r"^matches spy-camera AP pattern \((.+)\)$")
_RE_LAN_TIMEOUT_RETRY = re.compile(
    r"^LAN sweep timed out after ([0-9.]+)s — re-run with a larger --duration$"
)
_RE_LAN_TIMEOUT_PARTIAL = re.compile(
    r"^LAN sweep timed out after ([0-9.]+)s \(inspected (\d+) partial host\(s\)\)$"
)
_RE_ONVIF = re.compile(r"^ONVIF WS-Discovery \((.+)\)$")
_RE_CAMERA_OUI = re.compile(r"^camera vendor OUI \((.+)\)$")
_RE_UPNP_CAMERA = re.compile(r"^UPnP camera signature \((.+)\)$")
_RE_HOSTNAME_CLUE = re.compile(r"^camera hostname/Bonjour clue \((.+)\)$")
_RE_CAMERA_PORTS = re.compile(r"^camera ports open: (.+)$")
_RE_RTSP_CONFIRMED = re.compile(r"^RTSP OPTIONS confirmed \((.+)\)$")
_RE_HTTP_CAMERA_BANNER = re.compile(r"^HTTP camera banner \((.+)\)$")
_RE_BLE_TRACKER_SIG = re.compile(r"^BLE tracker signature \((.+)\)$")
_RE_BLE_SPYCAM = re.compile(r"^BLE name matches spy-camera pattern \((.+)\)$")
_RE_LAN_UNAVAILABLE = re.compile(r"^LAN unavailable: (.+)$")
_RE_WIFI_UNAVAILABLE = re.compile(r"^Wi-Fi scan unavailable: (.+)$")
_RE_BLE_UNAVAILABLE = re.compile(r"^BLE scan unavailable: (.+)$")
_RE_BLE_PERM_SETUP = re.compile(
    r"^BLE scan unavailable: Bluetooth permission (denied|restricted|not_determined)"
    r" — run 'diting setup' to grant Bluetooth access to (?:diting|diting-tianer)\.app$"
)
_RE_GW_UNAVAILABLE = re.compile(r"^Gateway audit unavailable: (.+)$")
_RE_GW_RISKY_PORTS = re.compile(r"^risky gateway ports open: (.+)$")
_RE_GW_UPNP_MAPPINGS = re.compile(
    r"^UPnP IGD has (\d+) active port-forwarding rule\(s\)$"
)
_RE_GW_DNS_HIJACK = re.compile(r"^DNS NXDOMAIN hijacking detected \((.+)\)$")


def _localize_checkup_text(text: str) -> str:
    """Translate structured English checkup reasons/notes for human output while
    keeping JSON payloads stable English."""
    # Exact catalog hits take precedence over generic `LAN unavailable:` /
    # `Wi-Fi scan unavailable:` fallback regexes so curated translations win.
    translated = t(text)
    if translated != text:
        return translated
    m = _RE_HIDDEN_CLOSE.match(text)
    if m:
        return t(
            "hidden SSID at very close range ({rssi} dBm >= {thresh} dBm)",
            rssi=m.group(1),
            thresh=m.group(2),
        )
    m = _RE_SPYCAM_PATTERN.match(text)
    if m:
        return t("matches spy-camera AP pattern ({label})", label=m.group(1))
    m = _RE_LAN_TIMEOUT_RETRY.match(text)
    if m:
        return t(
            "LAN sweep timed out after {sec}s — re-run with a larger --duration",
            sec=m.group(1),
        )
    m = _RE_LAN_TIMEOUT_PARTIAL.match(text)
    if m:
        return t(
            "LAN sweep timed out after {sec}s (inspected {n} partial host(s))",
            sec=m.group(1),
            n=m.group(2),
        )
    m = _RE_ONVIF.match(text)
    if m:
        return t("ONVIF WS-Discovery ({detail})", detail=m.group(1))
    m = _RE_CAMERA_OUI.match(text)
    if m:
        return t("camera vendor OUI ({vendor})", vendor=m.group(1))
    m = _RE_UPNP_CAMERA.match(text)
    if m:
        return t("UPnP camera signature ({banner})", banner=m.group(1))
    m = _RE_HOSTNAME_CLUE.match(text)
    if m:
        return t("camera hostname/Bonjour clue ({label})", label=m.group(1))
    m = _RE_CAMERA_PORTS.match(text)
    if m:
        return t("camera ports open: {ports}", ports=m.group(1))
    m = _RE_RTSP_CONFIRMED.match(text)
    if m:
        return t("RTSP OPTIONS confirmed ({banner})", banner=m.group(1))
    m = _RE_HTTP_CAMERA_BANNER.match(text)
    if m:
        return t("HTTP camera banner ({banner})", banner=m.group(1))
    m = _RE_BLE_TRACKER_SIG.match(text)
    if m:
        return t("BLE tracker signature ({detail})", detail=m.group(1))
    m = _RE_BLE_SPYCAM.match(text)
    if m:
        return t("BLE name matches spy-camera pattern ({name})", name=m.group(1))
    m = _RE_LAN_UNAVAILABLE.match(text)
    if m:
        return t("LAN unavailable: {reason}", reason=m.group(1))
    m = _RE_WIFI_UNAVAILABLE.match(text)
    if m:
        return t("Wi-Fi scan unavailable: {reason}", reason=m.group(1))
    m = _RE_BLE_PERM_SETUP.match(text)
    if m:
        return t(
            "BLE scan unavailable: Bluetooth permission {state} — run "
            "'diting setup' to grant Bluetooth access to diting.app",
            state=t(m.group(1)),
        )
    m = _RE_BLE_UNAVAILABLE.match(text)
    if m:
        return t("BLE scan unavailable: {reason}", reason=m.group(1))
    m = _RE_GW_UNAVAILABLE.match(text)
    if m:
        return t("Gateway audit unavailable: {reason}", reason=m.group(1))
    m = _RE_GW_RISKY_PORTS.match(text)
    if m:
        return t("risky gateway ports open: {ports}", ports=m.group(1))
    m = _RE_GW_UPNP_MAPPINGS.match(text)
    if m:
        return t(
            "UPnP IGD has {n} active port-forwarding rule(s)",
            n=m.group(1),
        )
    m = _RE_GW_DNS_HIJACK.match(text)
    if m:
        return t("DNS NXDOMAIN hijacking detected ({ips})", ips=m.group(1))
    return translated


def _print_report_human(report: CheckupReport) -> None:
    if report.verdict == "findings":
        verdict_label = t("FINDINGS")
    elif report.verdict == "unavailable":
        verdict_label = t("UNAVAILABLE")
    else:
        verdict_label = t("CLEAR")
    print(
        t(
            "Room privacy checkup — Verdict: {verdict}",
            verdict=verdict_label,
        )
    )
    if report.ble_probed:
        print(
            t(
                "  LAN hosts scanned: {lan} · ONVIF responders: {onvif} · Wi-Fi APs scanned: {wifi} · BLE devices: {ble}",
                lan=report.lan_hosts_scanned,
                onvif=len(report.onvif_devices),
                wifi=report.wifi_aps_scanned,
                ble=report.ble_devices_scanned,
            )
        )
    else:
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
                print(f"      - {_localize_checkup_text(reason)}")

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
                print(f"      - {_localize_checkup_text(reason)}")

    if report.ble_findings:
        print()
        print(t("Nearby BLE trackers & camera beacons:"))
        for item in report.ble_findings:
            conf = t("HIGH") if item.confidence == "high" else t("MEDIUM")
            cat = (
                t("Tracker") if item.category == "tracker" else t("BLE Camera")
            )
            rssi = f"{item.rssi_dbm} dBm" if item.rssi_dbm is not None else "n/a"
            print(f"  [{conf}] [{cat}] {t(item.label)} ({rssi}) · {item.identifier}")
            for reason in item.reasons:
                print(f"      - {_localize_checkup_text(reason)}")

    gw = report.gateway_audit
    if gw is not None and gw.verdict != "unavailable":
        print()
        gw_status = (
            t("FINDINGS") if gw.verdict == "findings" else t("CLEAR")
        )
        print(
            t(
                "Router / gateway security ({ip}) — {status}:",
                ip=gw.gateway_ip or "n/a",
                status=gw_status,
            )
        )
        if (
            gw.dns_latency_ms is not None
            or gw.dns_fake_ip_proxy
            or gw.dns_nxdomain_hijacked
        ):
            hijack_label = (
                t("skipped (local Fake-IP VPN/proxy)")
                if gw.dns_fake_ip_proxy
                else (t("yes") if gw.dns_nxdomain_hijacked else t("no"))
            )
            ms_label = (
                f"{gw.dns_latency_ms:.1f}"
                if gw.dns_latency_ms is not None
                else "n/a"
            )
            print(
                t(
                    "  DNS latency: {ms} ms · NXDOMAIN hijack: {hijack}",
                    ms=ms_label,
                    hijack=hijack_label,
                )
            )
        if gw.findings:
            for item in gw.findings:
                print(f"  - {_localize_checkup_text(item)}")
            for mapping in gw.upnp_mappings[:5]:
                if not mapping.enabled:
                    continue
                desc = f" ({mapping.description})" if mapping.description else ""
                print(
                    f"      -> {mapping.protocol} :{mapping.external_port} -> "
                    f"{mapping.internal_client}:{mapping.internal_port}{desc}"
                )
        else:
            print(
                t(
                    "  No risky management ports, UPnP port mappings, NAT-PMP exposure, or DNS hijacking detected."
                )
            )

    gw_has_findings = gw is not None and gw.verdict == "findings"
    if (
        not report.lan_findings
        and not report.wifi_findings
        and not report.ble_findings
        and not gw_has_findings
        and report.verdict != "unavailable"
    ):
        print()
        print(t("  No networked cameras or suspicious spy-camera APs detected."))

    if report.errors:
        print()
        print(t("Notes:"))
        for err in report.errors:
            print(f"  - {_localize_checkup_text(err)}")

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
    include_ble = True
    include_gateway = True
    duration_s = 20.0

    dur_present, raw_dur = _pop_arg_value(rest, "--duration")
    if dur_present:
        if raw_dur is None or not raw_dur.strip() or raw_dur.strip().startswith("-"):
            _usage_error(
                t("checkup: invalid --duration {val!r}", val=raw_dur or ""),
                json_mode=json_mode,
            )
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
        elif token == "--no-ble":
            include_ble = False
        elif token == "--no-gateway":
            include_gateway = False
        else:
            _usage_error(
                t("checkup: unknown option {opt!r}", opt=token),
                json_mode=json_mode,
            )

    report = asyncio.run(
        run_room_checkup(
            include_wifi=include_wifi,
            include_ports=include_ports,
            include_ble=include_ble,
            include_gateway=include_gateway,
            lan_duration_s=duration_s,
        )
    )

    if json_mode:
        print(json.dumps(report_to_dict(report), ensure_ascii=False))
    else:
        _print_report_human(report)

    # Exit 1 only when every requested sensor failed to collect anything.
    gw_ok = (
        report.gateway_audit is not None
        and report.gateway_audit.verdict != "unavailable"
    )
    all_failed = (
        report.lan_hosts_scanned == 0
        and len(report.onvif_devices) == 0
        and (not include_wifi or report.wifi_aps_scanned == 0)
        and (not include_ble or report.ble_devices_scanned == 0)
        and (not include_gateway or not gw_ok)
        and len(report.errors) > 0
    )
    if all_failed:
        sys.exit(1)
