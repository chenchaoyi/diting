"""Real `127.0.0.1` loopback socket integration tests for `gateway_audit.py`
and `camera_checkup.py` (zero mocked socket I/O)."""

from __future__ import annotations

import asyncio
import struct

import pytest

from diting import camera_checkup, gateway_audit


def test_loopback_upnp_igd_http_soap_nat_pmp_and_gateway_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spins up real `127.0.0.1` UDP SSDP, TCP HTTP UPnP IGD XML + SOAP
    `GetGenericPortMappingEntry`, UDP RFC 6886 NAT-PMP, and TCP risky-port
    servers and exercises `gateway_audit` over real kernel sockets."""

    async def _run():
        # 1. Start real HTTP UPnP IGD description + SOAP control server on 127.0.0.1
        async def _handle_http(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            raw = await reader.read(8192)
            req_text = raw.decode("utf-8", errors="replace")
            if req_text.startswith("GET /rootDesc.xml"):
                xml_body = (
                    b'<?xml version="1.0"?>'
                    b'<root xmlns="urn:schemas-upnp-org:device-1-0">'
                    b"<device><serviceList><service>"
                    b"<serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>"
                    b"<controlURL>/ctl/IPConn</controlURL>"
                    b"</service></serviceList></device></root>"
                )
                writer.write(
                    b"HTTP/1.0 200 OK\r\nContent-Type: text/xml\r\n"
                    + f"Content-Length: {len(xml_body)}\r\n\r\n".encode("ascii")
                    + xml_body
                )
            elif "GetGenericPortMappingEntry" in req_text and "<NewPortMappingIndex>0</NewPortMappingIndex>" in req_text:
                soap_ok = (
                    b'<?xml version="1.0"?>'
                    b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
                    b"<s:Body><u:GetGenericPortMappingEntryResponse "
                    b'xmlns:u="urn:schemas-upnp-org:service:WANIPConnection:1">'
                    b"<NewExternalPort>8554</NewExternalPort>"
                    b"<NewProtocol>TCP</NewProtocol>"
                    b"<NewInternalPort>554</NewInternalPort>"
                    b"<NewInternalClient>192.168.1.88</NewInternalClient>"
                    b"<NewEnabled>1</NewEnabled>"
                    b"<NewPortMappingDescription>NVR</NewPortMappingDescription>"
                    b"<NewLeaseDuration>3600</NewLeaseDuration>"
                    b"</u:GetGenericPortMappingEntryResponse></s:Body></s:Envelope>"
                )
                writer.write(
                    b"HTTP/1.0 200 OK\r\nContent-Type: text/xml\r\n"
                    + f"Content-Length: {len(soap_ok)}\r\n\r\n".encode("ascii")
                    + soap_ok
                )
            else:
                writer.write(b"HTTP/1.0 500 Internal Server Error\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()

        http_srv = await asyncio.start_server(_handle_http, "127.0.0.1", 0)
        http_port = http_srv.sockets[0].getsockname()[1]

        # 2. Start real UDP SSDP responder on 127.0.0.1
        class _SsdpServer(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                if b"M-SEARCH" in data:
                    reply = (
                        "HTTP/1.1 200 OK\r\n"
                        "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n"
                        f"LOCATION: http://127.0.0.1:{http_port}/rootDesc.xml\r\n"
                        "USN: uuid:igd-1\r\n\r\n"
                    ).encode("ascii")
                    self.transport.sendto(reply, addr)

        loop = asyncio.get_running_loop()
        ssdp_transport, _ = await loop.create_datagram_endpoint(
            _SsdpServer,
            local_addr=("127.0.0.1", 0),
        )
        ssdp_port = ssdp_transport.get_extra_info("sockname")[1]

        # 3. Start real UDP RFC 6886 NAT-PMP responder on 127.0.0.1
        class _NatPmpServer(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                if data == b"\x00\x00":
                    # version=0, opcode=128, result=0 (uint16), epoch=12345 (uint32), ip=203.0.113.42
                    pkt = struct.pack("!BBHI4B", 0, 128, 0, 12345, 203, 0, 113, 42)
                    self.transport.sendto(pkt, addr)

        nat_transport, _ = await loop.create_datagram_endpoint(
            _NatPmpServer,
            local_addr=("127.0.0.1", 0),
        )
        nat_port = nat_transport.get_extra_info("sockname")[1]

        # Verify production `is_lan_http_url` STILL rejects loopback before enabling
        # loopback test override for the local socket exchange.
        assert gateway_audit.is_lan_http_url(f"http://127.0.0.1:{http_port}/rootDesc.xml") is False
        orig_is_lan = gateway_audit.is_lan_http_url
        monkeypatch.setattr(
            gateway_audit,
            "is_lan_http_url",
            lambda url, *, expected_ip=None: (
                url.startswith(f"http://127.0.0.1:{http_port}/")
                or orig_is_lan(url, expected_ip=expected_ip)
            ),
        )
        monkeypatch.setattr(gateway_audit, "SSDP_MCAST_ADDR", "127.0.0.1")
        monkeypatch.setattr(gateway_audit, "SSDP_PORT", ssdp_port)
        monkeypatch.setattr(gateway_audit, "NAT_PMP_PORT", nat_port)

        try:
            async with http_srv:
                igd_found, mappings = await gateway_audit.probe_upnp_igd(
                    timeout_s=0.35,
                    gateway_ip="127.0.0.1",
                )
                assert igd_found is True
                assert len(mappings) == 1
                assert mappings[0].external_port == 8554
                assert mappings[0].internal_client == "192.168.1.88"

                nat_ok, ext_ip = await gateway_audit.probe_nat_pmp("127.0.0.1", timeout_s=0.5)
                assert nat_ok is True
                assert ext_ip == "203.0.113.42"

                open_ports = await gateway_audit.probe_gateway_ports(
                    "127.0.0.1",
                    ports=(http_port, 1),
                    timeout_s=0.4,
                )
                assert open_ports == (http_port,)
        finally:
            ssdp_transport.close()
            nat_transport.close()

    asyncio.run(_run())


def test_loopback_camera_rtsp_options_http_401_and_tarpit_timeout() -> None:
    """Spins up real `127.0.0.1` RTSP camera, AirPlay RTSP receiver, HTTP 401
    `WWW-Authenticate` camera, and silent tarpit TCP servers to verify
    `camera_checkup` banner probes over real sockets."""

    async def _run():
        # 1. Real RTSP IP camera server
        async def _rtsp_cam(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            req = await reader.read(512)
            assert b"OPTIONS * RTSP/1.0" in req
            writer.write(
                b"RTSP/1.0 200 OK\r\n"
                b"CSeq: 1\r\n"
                b"Server: Hikvision-RTSP/2.0\r\n"
                b"Public: OPTIONS, DESCRIBE, SETUP, PLAY\r\n\r\n"
            )
            await writer.drain()
            writer.close()

        # 2. Real AirPlay / AirTunes RTSP receiver (must be suppressed as non-camera)
        async def _rtsp_airplay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            await reader.read(512)
            writer.write(
                b"RTSP/1.0 200 OK\r\n"
                b"CSeq: 1\r\n"
                b"Server: AirTunes/775.3.1\r\n\r\n"
            )
            await writer.drain()
            writer.close()

        # 3. Real HTTP 401 camera digest-auth server
        async def _http_cam(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            req = await reader.read(512)
            assert b"GET / HTTP/1.0" in req
            writer.write(
                b"HTTP/1.0 401 Unauthorized\r\n"
                b'WWW-Authenticate: Digest realm="IPCamera Login", nonce="abc"\r\n'
                b"Content-Length: 0\r\n\r\n"
            )
            await writer.drain()
            writer.close()

        # 4. Silent tarpit server (accepts TCP, never sends a byte)
        async def _tarpit(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            try:
                await asyncio.sleep(2.0)
            finally:
                writer.close()

        s_cam = await asyncio.start_server(_rtsp_cam, "127.0.0.1", 0)
        s_air = await asyncio.start_server(_rtsp_airplay, "127.0.0.1", 0)
        s_http = await asyncio.start_server(_http_cam, "127.0.0.1", 0)
        s_tar = await asyncio.start_server(_tarpit, "127.0.0.1", 0)

        p_cam = s_cam.sockets[0].getsockname()[1]
        p_air = s_air.sockets[0].getsockname()[1]
        p_http = s_http.sockets[0].getsockname()[1]
        p_tar = s_tar.sockets[0].getsockname()[1]

        async with s_cam, s_air, s_http, s_tar:
            cam_banner = await camera_checkup.probe_rtsp_options("127.0.0.1", port=p_cam, timeout_s=0.5)
            assert cam_banner is not None and "Hikvision-RTSP" in cam_banner

            air_banner = await camera_checkup.probe_rtsp_options("127.0.0.1", port=p_air, timeout_s=0.5)
            assert air_banner is None

            http_banner = await camera_checkup.probe_http_camera_banner("127.0.0.1", port=p_http, timeout_s=0.5)
            assert http_banner is not None and "IPCamera" in http_banner

            tar_rtsp = await camera_checkup.probe_rtsp_options("127.0.0.1", port=p_tar, timeout_s=0.15)
            tar_http = await camera_checkup.probe_http_camera_banner("127.0.0.1", port=p_tar, timeout_s=0.15)
            assert tar_rtsp is None
            assert tar_http is None

    asyncio.run(_run())
