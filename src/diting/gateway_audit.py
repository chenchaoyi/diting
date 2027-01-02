"""Read-only router & gateway security audit for ``diting checkup``.

Checks four high-signal home/travel router exposures without modifying any
router configuration:

1. **UPnP IGD port-mapping enumeration** — SSDP M-SEARCH for
   ``InternetGatewayDevice`` followed by read-only SOAP
   ``GetGenericPortMappingEntry`` calls (capped at 32 entries, strictly
   LAN-IP URLs, XML DTD/entity declarations rejected).
2. **NAT-PMP exposure** — single 2-byte UDP request (``0x00 0x00``) to
   ``<gateway>:5351`` verifying whether automatic unauthenticated port mapping
   is enabled.
3. **Gateway management ports** — bounded TCP connect probes against common
   risky / admin ports (``21``, ``22``, ``23``, ``80``, ``443``, ``445``,
   ``5555``, ``7547``, ``8080``).
4. **DNS latency & NXDOMAIN hijack check** — resolves a standard domain for
   RTT and queries a random ``.invalid`` domain to spot ISP/router NXDOMAIN
   hijacking.
"""

from __future__ import annotations

import asyncio
import ipaddress
import secrets
import socket
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

SSDP_MCAST_ADDR = "239.255.255.250"
SSDP_PORT = 1900
NAT_PMP_PORT = 5351

GATEWAY_AUDIT_PORTS: tuple[int, ...] = (21, 22, 23, 80, 443, 445, 5555, 7547, 8080)
RISKY_GATEWAY_PORTS: frozenset[int] = frozenset({21, 23, 445, 5555, 7547})
HTTP_ADMIN_PORTS: frozenset[int] = frozenset({80, 8080})

GATEWAY_PORT_LABELS: dict[int, str] = {
    21: "FTP",
    22: "SSH",
    23: "Telnet",
    80: "HTTP",
    443: "HTTPS",
    445: "SMB",
    5555: "ADB",
    7547: "TR-069",
    8080: "HTTP-alt",
}

_MAX_XML_BYTES = 131072
_MAX_UPNP_MAPPINGS = 32


@dataclass(frozen=True, slots=True)
class UpnpPortMapping:
    """One active port-forwarding rule returned by a UPnP IGD gateway."""

    external_port: int
    protocol: str
    internal_client: str
    internal_port: int
    description: str = ""
    enabled: bool = True
    lease_duration: int | None = None


@dataclass(frozen=True, slots=True)
class GatewayAuditReport:
    """Structured result of a read-only router / gateway security audit."""

    gateway_ip: str | None
    verdict: str  # "clear" | "findings" | "unavailable"
    upnp_igd_found: bool = False
    upnp_mappings: tuple[UpnpPortMapping, ...] = ()
    nat_pmp_enabled: bool = False
    nat_pmp_external_ip: str | None = None
    open_ports: tuple[int, ...] = ()
    risky_ports: tuple[int, ...] = ()
    dns_latency_ms: float | None = None
    dns_nxdomain_hijacked: bool = False
    dns_hijack_ips: tuple[str, ...] = ()
    dns_fake_ip_proxy: bool = False
    findings: tuple[str, ...] = ()


# ---------- pure XML / wire parsers (hermetic, fail-soft) ----------


from ._net_probes import check_tcp_port as _check_tcp_port
from ._net_probes import local_tag as _local_tag
from ._net_probes import safe_parse_xml as _safe_parse_xml_base


def _safe_parse_xml(raw: bytes | str) -> ET.Element | None:
    return _safe_parse_xml_base(raw, max_bytes=_MAX_XML_BYTES)


def is_lan_http_url(url: str, *, expected_ip: str | None = None) -> bool:
    """Allow HTTP fetches only to RFC 1918 private IPv4 LAN endpoints.

    Link-local addresses (``169.254.0.0/16``, including cloud IMDS) and URLs
    with embedded credentials are rejected. When ``expected_ip`` is given, the
    URL host must match it exactly to prevent cross-host LAN SSRF.
    """
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port is not None and not (1 <= port <= 65535):
        return False
    try:
        addr = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return False
    if not (
        addr.version == 4
        and addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_unspecified
    ):
        return False
    if expected_ip is not None and str(addr) != expected_ip:
        return False
    return True


def parse_ssdp_igd_location(
    datagram: bytes | str,
    *,
    expected_ip: str | None = None,
) -> str | None:
    """Extract a safe LAN ``LOCATION`` URL from an SSDP M-SEARCH reply."""
    text = (
        datagram.decode("utf-8", errors="replace")
        if isinstance(datagram, (bytes, bytearray))
        else datagram
    )
    is_igd = "internetgatewaydevice" in text.lower() or "wanipconnection" in text.lower()
    if not is_igd:
        return None
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        if k.strip().lower() == "location":
            url = v.strip()
            if is_lan_http_url(url, expected_ip=expected_ip):
                return url
    return None


def parse_igd_control_url(
    xml_bytes: bytes | str,
    base_url: str,
    *,
    expected_ip: str | None = None,
) -> tuple[str, str] | None:
    """Find ``(service_type, absolute_control_url)`` for WANIPConnection /
    WANPPPConnection in a UPnP IGD device description XML.
    """
    root = _safe_parse_xml(xml_bytes)
    if root is None:
        return None
    pin_ip = expected_ip
    if pin_ip is None:
        try:
            pin_ip = urllib.parse.urlparse(base_url).hostname
        except ValueError:
            pin_ip = None
    for elem in root.iter():
        if _local_tag(elem.tag) != "service":
            continue
        svc_type = ""
        ctrl_url = ""
        for child in elem:
            lname = _local_tag(child.tag)
            if lname == "serviceType" and child.text:
                svc_type = child.text.strip()
            elif lname == "controlURL" and child.text:
                ctrl_url = child.text.strip()
        if (
            ctrl_url
            and (
                "WANIPConnection" in svc_type
                or "WANPPPConnection" in svc_type
            )
        ):
            resolved = urllib.parse.urljoin(base_url, ctrl_url)
            if is_lan_http_url(resolved, expected_ip=pin_ip):
                return (svc_type, resolved)
    return None


def build_upnp_port_mapping_soap(service_type: str, index: int) -> bytes:
    """Build a read-only ``GetGenericPortMappingEntry`` SOAP envelope."""
    from xml.sax.saxutils import quoteattr

    safe_svc = quoteattr(service_type)
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f"<u:GetGenericPortMappingEntry xmlns:u={safe_svc}>"
        f"<NewPortMappingIndex>{int(index)}</NewPortMappingIndex>"
        "</u:GetGenericPortMappingEntry>"
        "</s:Body>"
        "</s:Envelope>"
    )
    return xml.encode("utf-8")


def parse_port_mapping_response(xml_bytes: bytes | str) -> UpnpPortMapping | None:
    """Parse a ``GetGenericPortMappingEntryResponse`` SOAP XML payload."""
    root = _safe_parse_xml(xml_bytes)
    if root is None:
        return None
    fields: dict[str, str] = {}
    for elem in root.iter():
        lname = _local_tag(elem.tag)
        if elem.text is not None and lname.startswith("New"):
            fields[lname] = elem.text.strip()
    if "NewExternalPort" not in fields or "NewInternalClient" not in fields:
        return None
    try:
        ext_port = int(fields["NewExternalPort"])
        int_port = int(fields.get("NewInternalPort") or ext_port)
    except ValueError:
        return None
    if not (0 <= ext_port <= 65535 and 0 <= int_port <= 65535):
        return None
    lease: int | None = None
    if fields.get("NewLeaseDuration"):
        try:
            lease = int(fields["NewLeaseDuration"])
        except ValueError:
            lease = None
    enabled_raw = fields.get("NewEnabled", "1").lower()
    enabled = enabled_raw not in ("0", "false", "no")
    return UpnpPortMapping(
        external_port=ext_port,
        protocol=(fields.get("NewProtocol") or "TCP").upper(),
        internal_client=fields["NewInternalClient"],
        internal_port=int_port,
        description=fields.get("NewPortMappingDescription", ""),
        enabled=enabled,
        lease_duration=lease,
    )


def parse_nat_pmp_response(data: bytes) -> str | None:
    """Parse a 12-byte RFC 6886 NAT-PMP External Address Response.

    Returns the reported external IPv4 string when valid (version=0,
    opcode=128, result_code=0), else ``None``.
    """
    if len(data) < 12:
        return None
    version = data[0]
    opcode = data[1]
    result_code = int.from_bytes(data[2:4], "big")
    if version != 0 or opcode != 0x80 or result_code != 0:
        return None
    try:
        return str(ipaddress.IPv4Address(data[8:12]))
    except ValueError:
        return None


def assess_gateway_audit(
    *,
    gateway_ip: str | None,
    upnp_igd_found: bool = False,
    upnp_mappings: tuple[UpnpPortMapping, ...] = (),
    nat_pmp_enabled: bool = False,
    nat_pmp_external_ip: str | None = None,
    open_ports: tuple[int, ...] = (),
    dns_latency_ms: float | None = None,
    dns_nxdomain_hijacked: bool = False,
    dns_hijack_ips: tuple[str, ...] = (),
    dns_fake_ip_proxy: bool = False,
) -> GatewayAuditReport:
    """Pure scoring of gateway audit signals into honest, actionable findings."""
    if not gateway_ip:
        return GatewayAuditReport(
            gateway_ip=None,
            verdict="unavailable",
            dns_latency_ms=dns_latency_ms,
            dns_nxdomain_hijacked=dns_nxdomain_hijacked,
            dns_hijack_ips=dns_hijack_ips,
            dns_fake_ip_proxy=dns_fake_ip_proxy,
        )

    risky = tuple(sorted(p for p in open_ports if p in RISKY_GATEWAY_PORTS))
    findings: list[str] = []

    if risky:
        labels = ", ".join(
            f"{p} ({GATEWAY_PORT_LABELS.get(p, str(p))})" for p in risky
        )
        findings.append(f"risky gateway ports open: {labels}")

    active_mappings = [m for m in upnp_mappings if m.enabled]
    if active_mappings:
        findings.append(
            f"UPnP IGD has {len(active_mappings)} active port-forwarding rule(s)"
        )

    if nat_pmp_enabled:
        findings.append("NAT-PMP enabled on gateway (UDP 5351)")

    if dns_nxdomain_hijacked:
        ips = ", ".join(dns_hijack_ips[:3]) or "unknown"
        findings.append(f"DNS NXDOMAIN hijacking detected ({ips})")

    verdict = "findings" if findings else "clear"
    return GatewayAuditReport(
        gateway_ip=gateway_ip,
        verdict=verdict,
        upnp_igd_found=upnp_igd_found,
        upnp_mappings=tuple(upnp_mappings),
        nat_pmp_enabled=nat_pmp_enabled,
        nat_pmp_external_ip=nat_pmp_external_ip,
        open_ports=tuple(sorted(open_ports)),
        risky_ports=risky,
        dns_latency_ms=dns_latency_ms,
        dns_nxdomain_hijacked=dns_nxdomain_hijacked,
        dns_hijack_ips=tuple(dns_hijack_ips),
        dns_fake_ip_proxy=dns_fake_ip_proxy,
        findings=tuple(findings),
    )


# ---------- async network probes (fail-soft, bounded) ----------


async def _http_exchange(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    timeout_s: float = 1.2,
) -> tuple[int, bytes] | None:
    """Minimal HTTP/1.0 client over asyncio streams for local LAN UPnP XML."""
    if not is_lan_http_url(url):
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http":
        return None
    host = parsed.hostname
    if not host:
        return None
    port = parsed.port or 80
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    req_headers = {
        "Host": f"{host}:{port}",
        "Connection": "close",
    }
    if headers:
        req_headers.update(headers)
    if body:
        req_headers["Content-Length"] = str(len(body))
    head = (
        f"{method} {path} HTTP/1.0\r\n"
        + "".join(f"{k}: {v}\r\n" for k, v in req_headers.items())
        + "\r\n"
    ).encode("ascii", errors="replace")
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout_s,
        )
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        writer.write(head + body)
        await asyncio.wait_for(writer.drain(), timeout=timeout_s)
        chunks: list[bytes] = []
        total = 0
        deadline = asyncio.get_running_loop().time() + timeout_s
        while total < _MAX_XML_BYTES:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            chunk = await asyncio.wait_for(
                reader.read(_MAX_XML_BYTES - total),
                timeout=remaining,
            )
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        raw = b"".join(chunks)
    except (OSError, asyncio.TimeoutError):
        return None
    finally:
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=0.1)
        except Exception:  # noqa: BLE001
            pass
    sep = raw.find(b"\r\n\r\n")
    if sep < 0:
        return None
    status_line = raw[:sep].split(b"\r\n", 1)[0].decode("ascii", errors="replace")
    parts = status_line.split()
    try:
        status = int(parts[1]) if len(parts) >= 2 else 0
    except ValueError:
        status = 0
    return status, raw[sep + 4 :]


async def probe_upnp_igd(
    timeout_s: float = 1.5,
    *,
    gateway_ip: str | None = None,
) -> tuple[bool, tuple[UpnpPortMapping, ...]]:
    """Discover a local UPnP InternetGatewayDevice and enumerate port mappings."""
    loop = asyncio.get_running_loop()
    locations: list[str] = []

    class _SsdpProto(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            if gateway_ip and addr[0] != gateway_ip:
                return
            pin_ip = gateway_ip or addr[0]
            loc = parse_ssdp_igd_location(data, expected_ip=pin_ip)
            if loc and loc not in locations:
                locations.append(loc)

        def error_received(self, exc: Exception) -> None:
            pass

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        sock.bind(("0.0.0.0", 0))
    except OSError:
        sock.close()
        return False, ()

    transport = None
    try:
        transport, _ = await loop.create_datagram_endpoint(_SsdpProto, sock=sock)
        for st in (
            "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
            "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
        ):
            msg = (
                "M-SEARCH * HTTP/1.1\r\n"
                f"HOST: {SSDP_MCAST_ADDR}:{SSDP_PORT}\r\n"
                'MAN: "ssdp:discover"\r\n'
                "MX: 1\r\n"
                f"ST: {st}\r\n\r\n"
            ).encode("ascii")
            transport.sendto(msg, (SSDP_MCAST_ADDR, SSDP_PORT))
        await asyncio.sleep(max(0.3, timeout_s))
    except OSError:
        return False, ()
    finally:
        if transport is not None:
            transport.close()
        else:
            sock.close()

    if not locations:
        return False, ()

    mappings: list[UpnpPortMapping] = []
    for loc in locations[:2]:
        desc = await _http_exchange(loc, timeout_s=1.2)
        if desc is None or desc[0] != 200:
            continue
        ctrl = parse_igd_control_url(desc[1], loc, expected_ip=gateway_ip)
        if ctrl is None:
            continue
        svc_type, ctrl_url = ctrl
        clean_svc = svc_type.replace("\r", "").replace("\n", "").strip()
        if not clean_svc:
            continue
        for idx in range(_MAX_UPNP_MAPPINGS):
            soap = build_upnp_port_mapping_soap(clean_svc, idx)
            reply = await _http_exchange(
                ctrl_url,
                method="POST",
                headers={
                    "Content-Type": 'text/xml; charset="utf-8"',
                    "SOAPAction": f'"{clean_svc}#GetGenericPortMappingEntry"',
                },
                body=soap,
                timeout_s=0.9,
            )
            if reply is None or reply[0] != 200:
                break
            entry = parse_port_mapping_response(reply[1])
            if entry is None:
                break
            mappings.append(entry)
        break
    return True, tuple(mappings)


async def probe_nat_pmp(gateway_ip: str, timeout_s: float = 0.8) -> tuple[bool, str | None]:
    """Send a 2-byte RFC 6886 NAT-PMP external-address query to ``gateway_ip``."""
    if not gateway_ip:
        return False, None
    loop = asyncio.get_running_loop()
    result_fut: asyncio.Future[str | None] = loop.create_future()

    class _NatPmpProto(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            if not result_fut.done():
                ext = parse_nat_pmp_response(data)
                if ext is not None:
                    result_fut.set_result(ext)

        def error_received(self, exc: Exception) -> None:
            pass

    try:
        transport, _ = await loop.create_datagram_endpoint(
            _NatPmpProto,
            remote_addr=(gateway_ip, NAT_PMP_PORT),
        )
    except OSError:
        return False, None
    try:
        transport.sendto(b"\x00\x00")
        ext_ip = await asyncio.wait_for(result_fut, timeout=timeout_s)
        return (ext_ip is not None), ext_ip
    except (asyncio.TimeoutError, OSError):
        return False, None
    finally:
        transport.close()


async def probe_gateway_ports(
    gateway_ip: str,
    ports: tuple[int, ...] = GATEWAY_AUDIT_PORTS,
    timeout_s: float = 0.6,
) -> tuple[int, ...]:
    """Probe common gateway management/risky TCP ports."""
    if not gateway_ip:
        return ()
    results = await asyncio.gather(
        *(_check_tcp_port(gateway_ip, p, timeout_s) for p in ports),
        return_exceptions=True,
    )
    return tuple(p for p, ok in zip(ports, results, strict=True) if ok is True)


_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_IPV6_ULA_NET = ipaddress.ip_network("fc00::/7")


def _is_fake_ip_candidate(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if addr.version == 6:
        return addr in _IPV6_ULA_NET
    return addr in _FAKE_IP_NET or addr in _CGNAT_NET or addr.is_private


def classify_nxdomain_probe(
    ips_a: tuple[str, ...] | list[str],
    ips_b: tuple[str, ...] | list[str],
) -> tuple[bool, bool, tuple[str, ...]]:
    """Distinguish genuine NXDOMAIN hijacking from local Fake-IP TUN proxies.

    Returns ``(hijacked, fake_ip_proxy, ips)``:
    - Both empty -> ``(False, False, ())`` (clean NXDOMAIN).
    - Any IP in ``198.18.0.0/15`` (RFC 2544 Clash/Surge/Mihomo Fake-IP pool), OR
      two distinct `.invalid` queries returning *different* private/CGNAT IPs
      (rotating TUN allocator such as ``172.19.x.x``) -> ``(False, True, ips)``.
    - Otherwise (same redirect/portal IP across queries) -> ``(True, False, ips)``.
    """
    set_a = {s for s in ips_a if s}
    set_b = {s for s in ips_b if s}
    combined = tuple(sorted(set_a | set_b))
    if not combined:
        return False, False, ()
    for ip_str in combined:
        try:
            addr = ipaddress.ip_address(ip_str)
            if addr.version == 4 and addr in _FAKE_IP_NET:
                return False, True, combined
        except ValueError:
            pass
    if set_a and set_b and set_a != set_b and all(_is_fake_ip_candidate(ip) for ip in combined):
        return False, True, combined
    return True, False, combined


async def probe_dns_health(
    *,
    test_host: str = "example.com",
    timeout_s: float = 2.0,
) -> tuple[float | None, bool, tuple[str, ...], bool]:
    """Measure system DNS latency and check for NXDOMAIN hijacking."""
    loop = asyncio.get_running_loop()

    async def _lookup_latency() -> float | None:
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(
                loop.getaddrinfo(test_host, 80, type=socket.SOCK_STREAM),
                timeout=timeout_s,
            )
            return round((time.monotonic() - t0) * 1000.0, 1)
        except (OSError, asyncio.TimeoutError):
            return None

    async def _lookup_invalid(tag: str) -> list[str]:
        host = f"diting-nxcheck-{tag}-{secrets.token_hex(6)}.invalid"
        try:
            infos = await asyncio.wait_for(
                loop.getaddrinfo(host, 80, type=socket.SOCK_STREAM),
                timeout=timeout_s,
            )
            return sorted({str(info[4][0]) for info in infos if info[4]})
        except (OSError, asyncio.TimeoutError):
            return []

    # RFC 2606 guarantees `.invalid` never exists. Run latency + both
    # `.invalid` probes concurrently so worst-case wall time is 1× timeout_s.
    latency_ms, ips_a, ips_b = await asyncio.gather(
        _lookup_latency(),
        _lookup_invalid("a"),
        _lookup_invalid("b"),
    )
    hijacked, fake_ip_proxy, ips = classify_nxdomain_probe(ips_a, ips_b)
    return latency_ms, hijacked, ips, fake_ip_proxy


async def run_gateway_audit(
    gateway_ip: str | None,
    *,
    upnp_prober=None,
    nat_pmp_prober=None,
    port_prober=None,
    dns_prober=None,
) -> GatewayAuditReport:
    """Run the full read-only gateway security audit (fail-soft)."""
    if not gateway_ip:
        return GatewayAuditReport(gateway_ip=None, verdict="unavailable")

    upnp_fn = upnp_prober or probe_upnp_igd
    nat_fn = nat_pmp_prober or probe_nat_pmp
    port_fn = port_prober or probe_gateway_ports
    dns_fn = dns_prober or probe_dns_health

    upnp_res, nat_res, ports_res, dns_res = await asyncio.gather(
        upnp_fn() if upnp_prober is not None else probe_upnp_igd(gateway_ip=gateway_ip),
        nat_fn(gateway_ip),
        port_fn(gateway_ip),
        dns_fn(),
        return_exceptions=True,
    )

    upnp_found, upnp_mappings = (
        upnp_res if isinstance(upnp_res, tuple) else (False, ())
    )
    nat_enabled, nat_ext_ip = (
        nat_res if isinstance(nat_res, tuple) else (False, None)
    )
    open_ports = tuple(ports_res) if isinstance(ports_res, (tuple, list)) else ()
    if isinstance(dns_res, tuple) and len(dns_res) == 4:
        dns_ms, dns_hijacked, dns_ips, dns_fake_ip = dns_res
    elif isinstance(dns_res, tuple) and len(dns_res) == 3:
        dns_ms, dns_hijacked, dns_ips = dns_res
        dns_fake_ip = False
    else:
        dns_ms, dns_hijacked, dns_ips, dns_fake_ip = (None, False, (), False)

    return assess_gateway_audit(
        gateway_ip=gateway_ip,
        upnp_igd_found=bool(upnp_found),
        upnp_mappings=tuple(upnp_mappings),
        nat_pmp_enabled=bool(nat_enabled),
        nat_pmp_external_ip=nat_ext_ip,
        open_ports=open_ports,
        dns_latency_ms=dns_ms,
        dns_nxdomain_hijacked=bool(dns_hijacked),
        dns_hijack_ips=tuple(dns_ips),
        dns_fake_ip_proxy=bool(dns_fake_ip),
    )


def _build_gateway_findings_detail(audit: GatewayAuditReport) -> list[dict[str, str]]:
    """Build structured plain-language explanations and next-step remediation
    items for each gateway security finding."""
    from .i18n import t

    details: list[dict[str, str]] = []
    if audit.risky_ports:
        labels = ", ".join(
            f"{p} ({GATEWAY_PORT_LABELS.get(p, str(p))})" for p in audit.risky_ports
        )
        details.append(
            {
                "code": "risky_ports",
                "title": t("Router legacy management port open: {ports}", ports=labels),
                "why": t(
                    "Unencrypted or debug services (such as Telnet/FTP) let devices on your Wi-Fi read or guess the router password."
                ),
                "remediation": t(
                    "Open router settings ({gw}) -> System / Local Management -> disable Telnet, FTP, or remote debug ports.",
                    gw=audit.gateway_ip or "192.168.1.1",
                ),
            }
        )
    active_mappings = [m for m in audit.upnp_mappings if m.enabled]
    if active_mappings:
        details.append(
            {
                "code": "upnp_mappings",
                "title": t(
                    "Router UPnP exposed {count} internal port(s) to the internet",
                    count=len(active_mappings),
                ),
                "why": t(
                    "Apps or devices on your Wi-Fi automatically opened external ports without asking you."
                ),
                "remediation": t(
                    "Review mapped devices below; disable UPnP in router settings ({gw}) unless online gaming or P2P requires it.",
                    gw=audit.gateway_ip or "192.168.1.1",
                ),
            }
        )
    if audit.nat_pmp_enabled:
        details.append(
            {
                "code": "nat_pmp",
                "title": t("NAT-PMP automatic port forwarding is enabled"),
                "why": t(
                    "Any device on your Wi-Fi can request inbound internet port forwards via UDP 5351."
                ),
                "remediation": t(
                    "Open router settings ({gw}) -> Port Forwarding / UPnP -> turn off NAT-PMP if unused.",
                    gw=audit.gateway_ip or "192.168.1.1",
                ),
            }
        )
    if audit.dns_nxdomain_hijacked:
        ips = ", ".join(audit.dns_hijack_ips[:3]) or "unknown"
        details.append(
            {
                "code": "dns_hijack",
                "title": t("Router or ISP is redirecting unknown domain lookups ({ips})", ips=ips),
                "why": t(
                    "Mistyped domains are redirected instead of failing cleanly, which can intercept browsing or inject ads."
                ),
                "remediation": t(
                    "Set Wi-Fi or router DNS to a trusted resolver such as 223.5.5.5, 1.1.1.1, or 8.8.8.8 (unless on a hotel login page)."
                ),
            }
        )
    return details


def gateway_audit_to_dict(audit: GatewayAuditReport | None) -> dict[str, Any] | None:
    """Serialize ``GatewayAuditReport`` to stable English JSON keys."""
    if audit is None:
        return None
    return {
        "gateway_ip": audit.gateway_ip,
        "verdict": audit.verdict,
        "upnp_igd_found": audit.upnp_igd_found,
        "upnp_mappings": [
            {
                "external_port": m.external_port,
                "protocol": m.protocol,
                "internal_client": m.internal_client,
                "internal_port": m.internal_port,
                "description": m.description,
                "enabled": m.enabled,
                "lease_duration": m.lease_duration,
            }
            for m in audit.upnp_mappings
        ],
        "nat_pmp_enabled": audit.nat_pmp_enabled,
        "nat_pmp_external_ip": audit.nat_pmp_external_ip,
        "open_ports": list(audit.open_ports),
        "risky_ports": list(audit.risky_ports),
        "dns_latency_ms": audit.dns_latency_ms,
        "dns_nxdomain_hijacked": audit.dns_nxdomain_hijacked,
        "dns_hijack_ips": list(audit.dns_hijack_ips),
        "dns_fake_ip_proxy": audit.dns_fake_ip_proxy,
        "findings": list(audit.findings),
        "findings_detail": _build_gateway_findings_detail(audit),
    }
