"""Tests for room privacy / hidden-camera checkup engine and `diting checkup` CLI."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from diting import cli, i18n
from diting.camera_checkup import (
    CAMERA_TCP_PORTS,
    CheckupReport,
    OnvifCamera,
    assess_lan_host_camera,
    assess_wifi_ap_spycam,
    build_onvif_probe_packet,
    parse_onvif_probe_match,
    report_to_dict,
    run_room_checkup,
)
from diting.lan import LANHost
from diting.lan_classify import classify
from diting.models import ScanResult

_NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _restore_i18n_lang():
    saved = i18n._lang
    try:
        yield
    finally:
        i18n.set_lang(saved)


def _host(**overrides) -> LANHost:
    base = dict(
        mac="aa:bb:cc:dd:ee:01",
        ip="192.168.1.50",
        vendor=None,
        vendor_raw=None,
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        first_seen=_NOW,
        last_seen=_NOW,
        is_gateway=False,
        is_self=False,
        is_randomised_mac=False,
    )
    base.update(overrides)
    return LANHost(**base)


def _ap(**overrides) -> ScanResult:
    base = dict(
        ssid="Hotel-Guest",
        bssid="11:22:33:44:55:66",
        rssi_dbm=-65,
        noise_dbm=-92,
        channel=36,
        channel_width_mhz=40,
        channel_band="5 GHz",
        phy_mode="802.11ac",
        security="WPA2 Personal",
        timestamp=_NOW,
    )
    base.update(overrides)
    return ScanResult(**base)


# ---------- ONVIF WS-Discovery wire helpers ----------


def test_build_onvif_probe_packet_contains_nvt_type() -> None:
    pkt = build_onvif_probe_packet("uuid:test-1234")
    text = pkt.decode("utf-8")
    assert "uuid:test-1234" in text
    assert "dn:NetworkVideoTransmitter" in text
    assert "urn:schemas-xmlsoap-org:ws:2005:04:discovery" in text


def test_parse_onvif_probe_match_extracts_xaddrs_hardware_and_name() -> None:
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <SOAP-ENV:Envelope xmlns:SOAP-ENV="http://www.w3.org/2003/05/soap-envelope"
                       xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
                       xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
      <SOAP-ENV:Body>
        <d:ProbeMatches>
          <d:ProbeMatch>
            <d:Types>dn:NetworkVideoTransmitter</d:Types>
            <d:Scopes>
              onvif://www.onvif.org/type/video_encoder
              onvif://www.onvif.org/hardware/DS-2CD2143G2
              onvif://www.onvif.org/name/Hikvision%20MiniDome
            </d:Scopes>
            <d:XAddrs>http://192.168.1.50:80/onvif/device_service</d:XAddrs>
          </d:ProbeMatch>
        </d:ProbeMatches>
      </SOAP-ENV:Body>
    </SOAP-ENV:Envelope>
    """
    cam = parse_onvif_probe_match(xml, "192.168.1.50")
    assert cam is not None
    assert cam.ip == "192.168.1.50"
    assert cam.hardware == "DS-2CD2143G2"
    assert cam.name == "Hikvision MiniDome"
    assert cam.xaddrs == ("http://192.168.1.50:80/onvif/device_service",)
    assert "dn:NetworkVideoTransmitter" in cam.types


def test_parse_onvif_probe_match_fails_soft_on_garbage_xml() -> None:
    assert parse_onvif_probe_match(b"<broken", "192.168.1.50") is None
    assert parse_onvif_probe_match(b"", "192.168.1.50") is None
    assert parse_onvif_probe_match(b"<hello/>", "192.168.1.50") is None


# ---------- Expanded passive camera vendor classification ----------


@pytest.mark.parametrize(
    "vendor_raw",
    [
        "Hangzhou Xiongmai Technology Co., Ltd.",
        "Wyze Labs Inc",
        "Eufy Security",
        "Shenzhen Foscam Intelligent Technology Co., Ltd.",
        "Arlo Technologies",
        "Ring LLC",
        "HiSilicon Technologies Co., Ltd.",
        "Ingenic Semiconductor Co., Ltd.",
    ],
)
def test_lan_classify_recognizes_expanded_camera_vendors(vendor_raw: str) -> None:
    host = _host(vendor_raw=vendor_raw)
    assert classify(host) == "camera"


# ---------- LAN host camera scoring ----------


def test_assess_lan_host_camera_high_on_onvif_responder() -> None:
    host = _host(ip="192.168.1.60", vendor="Unknown")
    onvif = OnvifCamera(
        ip="192.168.1.60",
        xaddrs=("http://192.168.1.60/onvif/device_service",),
        hardware="IPC-HFW1230",
    )
    finding = assess_lan_host_camera(host, open_ports=(554,), onvif=onvif)
    assert finding is not None
    assert finding.confidence == "high"
    assert finding.open_ports == (554,)
    assert any("ONVIF" in r for r in finding.reasons)
    assert any("554" in r for r in finding.reasons)


def test_assess_lan_host_camera_high_on_vendor_plus_rtsp_port() -> None:
    host = _host(vendor="Xiongmai", vendor_raw="Hangzhou Xiongmai Technology", device_class="camera")
    finding = assess_lan_host_camera(host, open_ports=(554, 37777))
    assert finding is not None
    assert finding.confidence == "high"
    assert finding.open_ports == (554, 37777)


def test_assess_lan_host_camera_medium_on_single_port_only() -> None:
    host = _host(vendor="Generic Co")
    finding = assess_lan_host_camera(host, open_ports=(554,))
    assert finding is not None
    assert finding.confidence == "medium"


def test_assess_lan_host_camera_skips_gateway_and_self_without_onvif() -> None:
    assert assess_lan_host_camera(_host(is_gateway=True), open_ports=(8000,)) is None
    assert assess_lan_host_camera(_host(is_self=True), open_ports=(554,)) is None


def test_assess_lan_host_camera_returns_none_for_clean_host() -> None:
    host = _host(vendor="Apple", vendor_raw="Apple, Inc.", hostname="macbook.local")
    assert assess_lan_host_camera(host) is None


# ---------- Wi-Fi spy-camera AP scoring ----------


@pytest.mark.parametrize(
    "ssid",
    [
        "IPC-884920",
        "MV39481203",
        "V380-49102",
        "YCC365_9910",
        "HDWiFiCamPro",
        "CARE-AP-7712",
        "DGK-A1B2C3",
        "LOOKCAM_1234",
        "HIDVCAM_99",
        "BVCAM-001",
        "MYCAM_88",
    ],
)
def test_assess_wifi_ap_spycam_detects_known_prefixes(ssid: str) -> None:
    finding = assess_wifi_ap_spycam(_ap(ssid=ssid, rssi_dbm=-62))
    assert finding is not None
    assert finding.confidence == "high"
    assert finding.ssid == ssid


def test_assess_wifi_ap_spycam_detects_close_hidden_ssid() -> None:
    finding = assess_wifi_ap_spycam(_ap(ssid="", rssi_dbm=-48))
    assert finding is not None
    assert finding.confidence == "medium"
    assert finding.ssid is None
    assert any("hidden SSID" in r for r in finding.reasons)


def test_assess_wifi_ap_spycam_ignores_far_hidden_or_normal_ssid() -> None:
    assert assess_wifi_ap_spycam(_ap(ssid="", rssi_dbm=-75)) is None
    assert assess_wifi_ap_spycam(_ap(ssid="Marriott_Guest", rssi_dbm=-42)) is None


def test_assess_wifi_ap_spycam_abstains_on_macos_redacted_ap() -> None:
    """Location-redacted APs have ssid=None and bssid=None — never a hidden-SSID finding."""
    assert assess_wifi_ap_spycam(_ap(ssid=None, bssid=None, rssi_dbm=-40)) is None

    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=False,
            lan_hosts=[],
            wifi_aps=[_ap(ssid=None, bssid=None, rssi_dbm=-40)],
            onvif_devices=[],
        )
    )
    assert report.verdict == "clear"
    assert report.wifi_findings == ()
    assert any("redacted" in e.lower() for e in report.errors)


# ---------- End-to-end checkup runner + CLI ----------


def test_run_room_checkup_aggregates_lan_onvif_and_wifi() -> None:
    hosts = [
        _host(ip="192.168.1.1", mac="00:11:22:33:44:01", is_gateway=True),
        _host(ip="192.168.1.50", mac="00:11:22:33:44:50", vendor="Reolink", vendor_raw="Reolink Innovation", device_class="camera"),
    ]
    onvif = [OnvifCamera(ip="192.168.1.99", hardware="MiniCam")]
    aps = [_ap(ssid="MV1234567", rssi_dbm=-44), _ap(ssid="Hotel-5G", rssi_dbm=-50)]

    async def fake_prober(ip: str):
        return (554,) if ip == "192.168.1.50" else ()

    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=True,
            lan_hosts=hosts,
            wifi_aps=aps,
            onvif_devices=onvif,
            port_prober=fake_prober,
        )
    )
    assert report.verdict == "findings"
    assert report.lan_hosts_scanned == 2
    assert report.wifi_aps_scanned == 2
    assert len(report.lan_findings) == 2  # 192.168.1.50 + unmatched ONVIF 192.168.1.99
    assert len(report.wifi_findings) == 1
    assert report.wifi_findings[0].ssid == "MV1234567"

    payload = report_to_dict(report)
    assert payload["verdict"] == "findings"
    assert payload["limitations"]
    assert CAMERA_TCP_PORTS == (554, 8554, 1935, 8000, 37777)


def test_cli_checkup_json_and_help(monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.argv", ["diting", "checkup", "--help"])
    cli.main()
    help_out = capsys.readouterr().out
    assert "usage: diting checkup" in help_out
    assert "--no-ports" in help_out
    assert "--no-wifi" in help_out

    fake_report = CheckupReport(
        timestamp=_NOW,
        verdict="clear",
        lan_hosts_scanned=3,
        wifi_aps_scanned=0,
        onvif_devices=(),
        lan_findings=(),
        wifi_findings=(),
        ports_probed=False,
        wifi_probed=False,
    )

    async def fake_run(**kwargs):
        assert kwargs["include_ports"] is False
        assert kwargs["include_wifi"] is False
        return fake_report

    monkeypatch.setattr("diting.cli.checkup_cmd.run_room_checkup", fake_run)
    monkeypatch.setattr("sys.argv", ["diting", "checkup", "--no-ports", "--no-wifi", "--json"])
    cli.main()
    doc = json.loads(capsys.readouterr().out)
    assert doc["verdict"] == "clear"
    assert doc["lan_hosts_scanned"] == 3
    assert doc["ports_probed"] is False
    assert doc["wifi_probed"] is False
    assert doc["limitations"]


def test_cli_checkup_human_output_and_usage_error(monkeypatch, capsys) -> None:
    fake_report = CheckupReport(
        timestamp=_NOW,
        verdict="clear",
        lan_hosts_scanned=2,
        wifi_aps_scanned=4,
        onvif_devices=(),
        lan_findings=(),
        wifi_findings=(),
        ports_probed=True,
        wifi_probed=True,
    )

    async def fake_run(**_kwargs):
        return fake_report

    monkeypatch.setattr("diting.cli.checkup_cmd.run_room_checkup", fake_run)
    monkeypatch.setattr("sys.argv", ["diting", "checkup"])
    cli.main()
    out = capsys.readouterr().out
    assert "2" in out and "4" in out

    monkeypatch.setattr("sys.argv", ["diting", "checkup", "--bogus"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
