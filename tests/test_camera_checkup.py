"""Tests for room privacy / hidden-camera checkup engine and `diting checkup` CLI."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from diting import cli, i18n
from diting.ble import BLEDevice
from diting.camera_checkup import (
    CAMERA_TCP_PORTS,
    CheckupReport,
    OnvifCamera,
    assess_ble_surveillance,
    assess_lan_host_camera,
    assess_wifi_ap_spycam,
    build_onvif_probe_packet,
    parse_http_camera_banner,
    parse_onvif_probe_match,
    parse_rtsp_options_banner,
    report_to_dict,
    run_room_checkup,
)
from diting.gateway_audit import GatewayAuditReport, UpnpPortMapping
from diting.lan import LANHost
from diting.lan_classify import classify, is_random_mac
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
    assert CAMERA_TCP_PORTS == (
        554, 8554, 1935, 8000, 8080, 8899, 10554, 34567, 37777,
    )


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


# ---------- IEEE 802.3 LAA random MAC, RTSP/HTTP banners, BLE & gateway ----------


def _ble(**overrides) -> BLEDevice:
    base = dict(
        identifier="11111111-2222-3333-4444-555555555555",
        name=None,
        vendor=None,
        vendor_id=None,
        services=(),
        rssi_dbm=-58,
        is_connectable=False,
        first_seen=_NOW,
        last_seen=_NOW,
        ad_count=3,
    )
    base.update(overrides)
    return BLEDevice(**base)


def test_is_random_mac_ieee_802_3_laa_and_multicast_exclusion() -> None:
    assert is_random_mac("da:a1:19:01:02:03") is True
    assert is_random_mac("02-11-22-33-44-55") is True
    assert is_random_mac("3c:22:fb:01:02:03") is False
    # Multicast bit (0x01) set — NOT a unicast randomized device MAC
    assert is_random_mac("03:11:22:33:44:55") is False
    assert is_random_mac("ff:ff:ff:ff:ff:ff") is False
    assert is_random_mac(None) is False
    assert is_random_mac("bad-mac") is False


def test_rtsp_options_and_http_camera_banner_parsers_and_promotion() -> None:
    rtsp_raw = (
        b"RTSP/1.0 200 OK\r\n"
        b"CSeq: 1\r\n"
        b"Public: OPTIONS, DESCRIBE, SETUP, PLAY\r\n\r\n"
    )
    rtsp_banner = parse_rtsp_options_banner(rtsp_raw)
    assert rtsp_banner is not None
    assert "RTSP/1.0 200 OK" in rtsp_banner
    assert parse_rtsp_options_banner(b"HTTP/1.1 200 OK\r\n\r\n") is None

    http_raw = (
        b"HTTP/1.0 200 OK\r\n"
        b"Server: GoAhead-Webs\r\n"
        b"Content-Type: text/html\r\n\r\n"
        b"<html><head><title>NETSurveillance WEB</title></head></html>"
    )
    http_banner = parse_http_camera_banner(http_raw)
    assert http_banner == "title: NETSurveillance WEB"

    auth_raw = (
        b"HTTP/1.1 401 Unauthorized\r\n"
        b'WWW-Authenticate: Digest realm="IP Camera"\r\n\r\n'
    )
    assert parse_http_camera_banner(auth_raw) == 'auth: Digest realm="IP Camera"'
    assert parse_http_camera_banner(b"<html><title>Router Login</title></html>") is None

    # Generic web ports alone (8080/8899) abstain without a camera banner
    host = _host(vendor="Generic Co")
    assert assess_lan_host_camera(host, open_ports=(8080, 8899)) is None

    # Verified RTSP banner promotes single port 554 from medium -> high
    promoted = assess_lan_host_camera(
        host, open_ports=(554,), rtsp_banner=rtsp_banner
    )
    assert promoted is not None
    assert promoted.confidence == "high"
    assert any("RTSP OPTIONS confirmed" in r for r in promoted.reasons)

    # Verified HTTP camera banner promotes port 8080 into a high finding
    http_promoted = assess_lan_host_camera(
        host, open_ports=(8080,), http_banner=http_banner
    )
    assert http_promoted is not None
    assert http_promoted.confidence == "high"
    assert any("HTTP camera banner" in r for r in http_promoted.reasons)


def test_assess_ble_surveillance_detects_trackers_and_ble_spycams() -> None:
    airtag = _ble(vendor="Apple, Inc.", vendor_id=0x004C, manufacturer_hex="4c00121910aabbcc")
    f_airtag = assess_ble_surveillance(airtag)
    assert f_airtag is not None
    assert f_airtag.category == "tracker"
    assert f_airtag.confidence == "high"

    smarttag = _ble(services=("0000FD5A-0000-1000-8000-00805F9B34FB",))
    f_st = assess_ble_surveillance(smarttag)
    assert f_st is not None and f_st.category == "tracker"
    assert any("FD5A" in r for r in f_st.reasons)

    tile = _ble(service_data=(("FEED", "010203"),))
    assert assess_ble_surveillance(tile) is not None

    chipolo = _ble(services=("FE33",))
    assert assess_ble_surveillance(chipolo) is not None

    fmdn = _ble(service_data=(("FEAA", "40" + "11" * 20),))
    f_fmdn = assess_ble_surveillance(fmdn)
    assert f_fmdn is not None and f_fmdn.category == "tracker"
    assert any("FEAA" in r for r in f_fmdn.reasons)

    # Google Fast Pair headphones (FE2C) must NOT false-positive as trackers.
    fast_pair_headphones = _ble(name="WH-1000XM5", services=("FE2C",), service_data=(("FE2C", "d5bc6b"),))
    assert assess_ble_surveillance(fast_pair_headphones) is None

    # Nearby 2-byte Apple Find My heartbeat & AirPods compound frames must NOT false-positive.
    nearby_apple = _ble(type="Find My target", vendor="Apple, Inc.", vendor_id=0x004C, manufacturer_hex="4c0012020002")
    assert assess_ble_surveillance(nearby_apple) is None
    airpods_compound = _ble(
        name="Chaoyi's AirPods Pro",
        type="AirPods Pro",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        manufacturer_hex="4c0012026e010711061520094ae4e45b020000000006441700",
    )
    assert assess_ble_surveillance(airpods_compound) is None

    ble_cam = _ble(name="V380_CAM_12", rssi_dbm=-52)
    f_cam = assess_ble_surveillance(ble_cam)
    assert f_cam is not None
    assert f_cam.category == "camera"
    assert f_cam.confidence == "high"

    benign = _ble(name="Bose QC45", vendor="Bose", services=("FEBE",))
    assert assess_ble_surveillance(benign) is None


def test_run_room_checkup_with_ble_banners_and_gateway_audit_and_zh_cli(
    monkeypatch, capsys
) -> None:
    hosts = [
        _host(ip="192.168.1.1", mac="00:11:22:33:44:01", is_gateway=True),
        _host(ip="192.168.1.77", mac="00:11:22:33:44:77", vendor="Generic"),
    ]
    ble_devs = [
        _ble(identifier="airtag-1", vendor="Apple, Inc.", manufacturer_hex="4c00121910aa", rssi_dbm=-49),
        _ble(identifier="speaker-1", name="HomePod", vendor="Apple, Inc.", rssi_dbm=-62),
    ]

    async def fake_ports(ip: str):
        return (554, 8080) if ip == "192.168.1.77" else ()

    async def fake_banners(ip: str, ports: tuple[int, ...]):
        assert 554 in ports
        return ("RTSP/1.0 200 OK (DESCRIBE, PLAY)", "title: NETSurveillance WEB")

    async def fake_gw(gw_ip: str | None):
        assert gw_ip == "192.168.1.1"
        return GatewayAuditReport(
            gateway_ip="192.168.1.1",
            verdict="findings",
            upnp_igd_found=True,
            upnp_mappings=(
                UpnpPortMapping(
                    external_port=554,
                    protocol="TCP",
                    internal_client="192.168.1.77",
                    internal_port=554,
                    description="Cam",
                    enabled=True,
                ),
            ),
            nat_pmp_enabled=True,
            open_ports=(23, 80),
            risky_ports=(23,),
            dns_latency_ms=15.0,
            dns_nxdomain_hijacked=False,
            findings=(
                "risky gateway ports open: 23 (Telnet)",
                "UPnP IGD has 1 active port-forwarding rule(s)",
                "NAT-PMP enabled on gateway (UDP 5351)",
            ),
        )

    report = asyncio.run(
        run_room_checkup(
            include_wifi=False,
            include_ports=True,
            include_ble=True,
            include_gateway=True,
            lan_hosts=hosts,
            onvif_devices=[],
            ble_devices=ble_devs,
            port_prober=fake_ports,
            banner_prober=fake_banners,
            gateway_auditor=fake_gw,
        )
    )
    assert report.verdict == "findings"
    assert report.ble_devices_scanned == 2
    assert len(report.ble_findings) == 1
    assert report.lan_findings[0].confidence == "high"
    assert report.gateway_audit is not None
    assert report.gateway_audit.verdict == "findings"

    payload = report_to_dict(report)
    assert payload["ble_probed"] is True
    assert payload["gateway_probed"] is True
    assert len(payload["ble_findings"]) == 1
    assert payload["gateway_audit"]["nat_pmp_enabled"] is True

    # Verify CLI --no-ble / --no-gateway flag wiring and ZH rendering
    i18n.set_lang("zh")

    async def fake_cli_run(**kwargs):
        assert kwargs["include_ble"] is False
        assert kwargs["include_gateway"] is False
        return report

    monkeypatch.setattr("diting.cli.checkup_cmd.run_room_checkup", fake_cli_run)
    monkeypatch.setattr(
        "sys.argv", ["diting", "--lang", "zh", "checkup", "--no-ble", "--no-gateway"]
    )
    cli.main()
    out = capsys.readouterr().out
    assert "附近蓝牙追踪器与摄像头信标" in out
    assert "路由器 / 网关安全体检" in out
    assert "RTSP OPTIONS 协议确认" in out
    assert "UPnP IGD 存在 1 条生效的端口映射规则" in out


def test_classify_nxdomain_probe_separates_fake_ip_proxy_from_hijack() -> None:
    from diting.gateway_audit import classify_nxdomain_probe

    assert classify_nxdomain_probe([], []) == (False, False, ())
    # Rotating TUN Fake-IP (e.g. 172.19.3.87 vs 172.19.3.88) -> local proxy
    hijacked, fake_ip, ips = classify_nxdomain_probe(["172.19.3.87"], ["172.19.3.88"])
    assert not hijacked
    assert fake_ip
    assert ips == ("172.19.3.87", "172.19.3.88")
    # Clash / Surge RFC 2544 Fake-IP pool (198.18.0.0/15) -> local proxy
    hijacked, fake_ip, _ = classify_nxdomain_probe(["198.18.0.12"], ["198.18.0.12"])
    assert not hijacked
    assert fake_ip
    # Same non-Fake-IP redirect across both queries -> real hijack
    hijacked, fake_ip, ips = classify_nxdomain_probe(["203.0.113.5"], ["203.0.113.5"])
    assert hijacked
    assert not fake_ip
    assert ips == ("203.0.113.5",)


def test_tui_bonjour_peer_vendor_inheritance() -> None:
    from datetime import timedelta
    from diting.mdns import BonjourDevice
    from diting.tui.app import _bonjour_by_host_rows, _bonjour_row_line

    now = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    ssh_dev = BonjourDevice(
        name="ccy MBP._ssh._tcp.local.",
        service_type="_ssh._tcp.local.",
        category="SSH",
        vendor=None,
        host="ccy-MBP.local.",
        port=22,
        addresses=("11.10.160.160",),
        txt={},
        first_seen=now,
        last_seen=now,
    )
    airplay_dev = BonjourDevice(
        name="ccy MBP._airplay._tcp.local.",
        service_type="_airplay._tcp.local.",
        category="AirPlay",
        vendor="Apple, Inc.",
        host="ccy-MBP.local.",
        port=7000,
        addresses=("11.10.160.160",),
        txt={},
        first_seen=now,
        last_seen=now - timedelta(seconds=5),
    )
    row = _bonjour_row_line(ssh_dev, now, host_vendors={"ccy-mbp": "Apple, Inc."})
    assert "Apple, Inc." in row.plain
    assert "(unknown)" not in row.plain

    # Even when the freshest service on a host has vendor=None (SSH), by-host
    # borrows the sibling service's vendor (Apple, Inc.).
    grouped_rows = _bonjour_by_host_rows([ssh_dev, airplay_dev], now)
    assert len(grouped_rows) == 1
    assert "Apple, Inc." in grouped_rows[0][0].plain
    assert "(unknown)" not in grouped_rows[0][0].plain
