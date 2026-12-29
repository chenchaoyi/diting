"""Tests for read-only router & gateway security audit (`src/diting/gateway_audit.py`)."""

from __future__ import annotations

import asyncio
import struct

import pytest

from diting.gateway_audit import (
    UpnpPortMapping,
    assess_gateway_audit,
    build_upnp_port_mapping_soap,
    gateway_audit_to_dict,
    is_lan_http_url,
    parse_igd_control_url,
    parse_nat_pmp_response,
    parse_port_mapping_response,
    parse_ssdp_igd_location,
    run_gateway_audit,
)


# ---------- LAN-only SSRF guard ----------


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://192.168.1.1:5000/rootDesc.xml", True),
        ("http://10.0.0.1/igd.xml", True),
        ("http://172.16.0.1:49152/desc.xml", True),
        ("http://169.254.1.1/desc.xml", False),
        ("http://169.254.169.254/latest/meta-data/", False),
        ("http://8.8.8.8/evil.xml", False),
        ("http://127.0.0.1/local.xml", False),
        ("https://example.com/igd.xml", False),
        ("file:///etc/passwd", False),
        ("not-a-url", False),
    ],
)
def test_is_lan_http_url_guards_ssrf(url: str, expected: bool) -> None:
    assert is_lan_http_url(url) is expected


# ---------- SSDP & UPnP IGD XML / SOAP parsing ----------


def test_parse_ssdp_igd_location_extracts_lan_location_and_rejects_external() -> None:
    good = (
        b"HTTP/1.1 200 OK\r\n"
        b"CACHE-CONTROL: max-age=120\r\n"
        b"LOCATION: http://192.168.1.1:5000/rootDesc.xml\r\n"
        b"ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n"
    )
    assert (
        parse_ssdp_igd_location(good)
        == "http://192.168.1.1:5000/rootDesc.xml"
    )

    external = (
        b"HTTP/1.1 200 OK\r\n"
        b"LOCATION: http://1.1.1.1/evil.xml\r\n\r\n"
    )
    assert parse_ssdp_igd_location(external) is None


def test_parse_igd_control_url_extracts_wan_ip_connection_and_rejects_dtd() -> None:
    xml = b"""<?xml version="1.0"?>
    <root xmlns="urn:schemas-upnp-org:device-1-0">
      <device>
        <deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType>
        <serviceList>
          <service>
            <serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
            <controlURL>/ctl/IPConn</controlURL>
          </service>
        </serviceList>
      </device>
    </root>
    """
    res = parse_igd_control_url(xml, "http://192.168.1.1:5000/rootDesc.xml")
    assert res == (
        "urn:schemas-upnp-org:service:WANIPConnection:1",
        "http://192.168.1.1:5000/ctl/IPConn",
    )

    xxe = b"<!DOCTYPE foo [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]><root/>"
    assert (
        parse_igd_control_url(xxe, "http://192.168.1.1:5000/rootDesc.xml")
        is None
    )


def test_upnp_port_mapping_soap_builder_and_parser() -> None:
    body = build_upnp_port_mapping_soap(
        "urn:schemas-upnp-org:service:WANIPConnection:1", 0
    )
    assert b"<NewPortMappingIndex>0</NewPortMappingIndex>" in body

    soap_reply = b"""<?xml version="1.0"?>
    <s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
      <s:Body>
        <u:GetGenericPortMappingEntryResponse
            xmlns:u="urn:schemas-upnp-org:service:WANIPConnection:1">
          <NewExternalPort>8080</NewExternalPort>
          <NewProtocol>TCP</NewProtocol>
          <NewInternalPort>80</NewInternalPort>
          <NewInternalClient>192.168.1.50</NewInternalClient>
          <NewEnabled>1</NewEnabled>
          <NewPortMappingDescription>IPCam Stream</NewPortMappingDescription>
          <NewLeaseDuration>0</NewLeaseDuration>
        </u:GetGenericPortMappingEntryResponse>
      </s:Body>
    </s:Envelope>
    """
    m = parse_port_mapping_response(soap_reply)
    assert m == UpnpPortMapping(
        external_port=8080,
        protocol="TCP",
        internal_client="192.168.1.50",
        internal_port=80,
        description="IPCam Stream",
        enabled=True,
        lease_duration=0,
    )
    assert parse_port_mapping_response(b"<broken") is None


# ---------- NAT-PMP binary parser ----------


def test_parse_nat_pmp_response_parses_v0_reply_and_rejects_bad_packets() -> None:
    pkt = struct.pack("!BBHI4B", 0, 128, 0, 12345, 203, 0, 113, 42)
    assert parse_nat_pmp_response(pkt) == "203.0.113.42"

    # Non-zero result code means NAT-PMP rejected the query
    err_pkt = struct.pack("!BBHI4B", 0, 128, 3, 12345, 0, 0, 0, 0)
    assert parse_nat_pmp_response(err_pkt) is None
    assert parse_nat_pmp_response(b"\x00\x80") is None


# ---------- Pure assessment + end-to-end runner ----------


def test_assess_gateway_audit_clear_vs_findings() -> None:
    clean = assess_gateway_audit(
        gateway_ip="192.168.1.1",
        open_ports=(80, 443),
        dns_latency_ms=14.2,
        dns_nxdomain_hijacked=False,
    )
    assert clean.verdict == "clear"
    assert clean.risky_ports == ()
    assert clean.findings == ()

    risky = assess_gateway_audit(
        gateway_ip="192.168.1.1",
        upnp_igd_found=True,
        upnp_mappings=(
            UpnpPortMapping(
                external_port=554,
                protocol="TCP",
                internal_client="192.168.1.50",
                internal_port=554,
                description="Cam",
                enabled=True,
            ),
        ),
        nat_pmp_enabled=True,
        nat_pmp_external_ip="203.0.113.9",
        open_ports=(23, 80, 7547),
        dns_latency_ms=22.5,
        dns_nxdomain_hijacked=True,
        dns_hijack_ips=("198.51.100.1",),
    )
    assert risky.verdict == "findings"
    assert risky.risky_ports == (23, 7547)
    assert any("23" in f and "7547" in f for f in risky.findings)
    assert any("UPnP IGD has 1 active" in f for f in risky.findings)
    assert any("NAT-PMP" in f for f in risky.findings)
    assert any("DNS NXDOMAIN hijacking" in f for f in risky.findings)

    doc = gateway_audit_to_dict(risky)
    assert doc is not None
    assert doc["nat_pmp_enabled"] is True
    assert doc["upnp_mappings"][0]["external_port"] == 554
    assert doc["risky_ports"] == [23, 7547]


def test_run_gateway_audit_offline_with_stubs() -> None:
    async def fake_upnp():
        return True, (
            UpnpPortMapping(
                external_port=34567,
                protocol="TCP",
                internal_client="192.168.1.60",
                internal_port=34567,
                description="DVR",
                enabled=True,
            ),
        )

    async def fake_nat(_ip: str):
        return True, "198.51.100.7"

    async def fake_ports(_ip: str):
        return (23, 80)

    async def fake_dns():
        return (11.3, False, ())

    report = asyncio.run(
        run_gateway_audit(
            "192.168.1.1",
            upnp_prober=fake_upnp,
            nat_pmp_prober=fake_nat,
            port_prober=fake_ports,
            dns_prober=fake_dns,
        )
    )
    assert report.verdict == "findings"
    assert report.nat_pmp_enabled is True
    assert report.risky_ports == (23,)
    assert len(report.upnp_mappings) == 1

    unavail = asyncio.run(run_gateway_audit(None))
    assert unavail.verdict == "unavailable"
