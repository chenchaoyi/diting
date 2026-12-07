"""Room privacy / hidden-camera checkup engine.

Explicit, user-invoked defensive room inspection combining:

1. **ONVIF WS-Discovery** (UDP multicast ``239.255.255.250:3702`` for
   ``dn:NetworkVideoTransmitter``) — catches compliant IP cameras and NVRs on
   the local subnet without credentials.
2. **Bounded camera TCP port probes** (``554`` RTSP, ``8554`` alt-RTSP,
   ``1935`` RTMP, ``8000`` Hikvision SDK, ``37777`` Dahua/Xiongmai DVR) —
   strictly run only when the user explicitly runs ``diting checkup`` (never
   from the passive background ``LANInventoryPoller``).
3. **LAN host camera heuristics** — combines ONVIF, open camera ports,
   camera OUI vendor, UPnP server banners, and Bonjour/hostname clues into
   honest ``high`` / ``medium`` confidence findings with concrete evidence.
4. **Wi-Fi spy-camera AP heuristics** — detects direct-AP SSID prefixes used
   by common off-the-shelf hidden cameras (``IPC-*``, ``MV\\d{5,}``, ``V380*``,
   ``YCC365*``, ``HDWiFiCam*``, ``CARE-AP*``, ``DGK-*``, ``LOOKCAM*``,
   ``HIDVCAM*``, ``BVCAM*``, ``MYCAM*``) and very close-range hidden SSIDs
   (``RSSI >= -55 dBm``).

Physical boundary (always surfaced in reports): offline SD-card or cellular
cameras emit no local LAN or Wi-Fi traffic and cannot be detected by network
scans — physical and optical inspection is still required.
"""

from __future__ import annotations

import asyncio
import re
import socket
import urllib.parse
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from xml.etree import ElementTree as ET

from .lan import LANHost
from .lan_classify import is_camera_vendor
from .models import ScanResult

ONVIF_MCAST_ADDR = "239.255.255.250"
ONVIF_PORT = 3702

# Camera-associated TCP ports:
#   554   — RTSP
#   8554  — alternate RTSP
#   1935  — RTMP
#   8000  — Hikvision / generic IP camera SDK/HTTP
#   37777 — Dahua / Xiongmai DVR/IPC media port
CAMERA_TCP_PORTS: tuple[int, ...] = (554, 8554, 1935, 8000, 37777)
_STREAM_TCP_PORTS: frozenset[int] = frozenset({554, 8554, 1935})
# Ports that are strongly camera-specific even without a vendor/banner clue.
# Port 8000 is shared by generic HTTP dev/admin servers, so it only counts when
# corroborated by another camera port or camera vendor/banner/ONVIF clue.
_STRONG_CAMERA_PORTS: frozenset[int] = frozenset({554, 8554, 1935, 37777})
_ONVIF_MAX_XML_BYTES = 65536
_ONVIF_EVIDENCE_NEEDLES: tuple[str, ...] = (
    "networkvideotransmitter",
    "onvif",
    ":nvt",
)
_PORT_LABELS: dict[int, str] = {
    554: "RTSP",
    8554: "RTSP-alt",
    1935: "RTMP",
    8000: "Camera-SDK/HTTP",
    37777: "DVR/IPC",
}

_PORT_CONCURRENCY = 24
_DEFAULT_PORT_TIMEOUT_S = 0.6
_DEFAULT_ONVIF_TIMEOUT_S = 2.5
_CLOSE_HIDDEN_AP_RSSI_DBM = -55

_CAMERA_UPNP_NEEDLES: tuple[str, ...] = (
    "hikvision",
    "dahua",
    "axis",
    "ip-cam",
    "ipcam",
    "netcam",
    "onvif",
    "reolink",
    "ezviz",
    "foscam",
    "amcrest",
    "tapo",
    "imou",
    "wyze",
)

_CAMERA_NAME_NEEDLES: tuple[str, ...] = (
    "ipcam",
    "ip-cam",
    "netcam",
    "webcam",
    "hikvision",
    "dahua",
    "reolink",
    "ezviz",
    "foscam",
    "amcrest",
    "wyzecam",
    "tapo-c",
    "onvif",
    "nvr",
    "dvr",
    "cctv",
)

_SPYCAM_SSID_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^IPC[-_]?[A-Z0-9]{4,}$", re.IGNORECASE), "IPC-*"),
    (re.compile(r"^MV\d{5,}$", re.IGNORECASE), "MV<digits> (V380)"),
    (re.compile(r"^V380[-_]?[A-Z0-9]*$", re.IGNORECASE), "V380*"),
    (re.compile(r"^YCC365[-_]?[A-Z0-9]*$", re.IGNORECASE), "YCC365*"),
    (re.compile(r"^HDWiFiCam[-_]?[A-Z0-9]*$", re.IGNORECASE), "HDWiFiCam*"),
    (re.compile(r"^CARE[-_]?AP[-_]?[A-Z0-9]*$", re.IGNORECASE), "CARE-AP*"),
    (re.compile(r"^DGK[-_][A-Z0-9]{4,}$", re.IGNORECASE), "DGK-*"),
    (re.compile(r"^LOOKCAM[-_]?[A-Z0-9]*$", re.IGNORECASE), "LOOKCAM*"),
    (re.compile(r"^HIDVCAM[-_]?[A-Z0-9]*$", re.IGNORECASE), "HIDVCAM*"),
    (re.compile(r"^BVCAM[-_]?[A-Z0-9]*$", re.IGNORECASE), "BVCAM*"),
    (re.compile(r"^MYCAM[-_]?[A-Z0-9]*$", re.IGNORECASE), "MYCAM*"),
)

PHYSICAL_LIMITATIONS: tuple[str, ...] = (
    "Offline SD-card cameras and cellular-only cameras do not appear on local LAN or Wi-Fi scans.",
    "Network scans check reachable LAN hosts and nearby Wi-Fi beacons only; inspect mirrors, smoke detectors, power adapters, and clocks visually or with an optical IR/glint assistant.",
)


@dataclass(frozen=True, slots=True)
class OnvifCamera:
    """One device that answered an ONVIF WS-Discovery probe."""

    ip: str
    xaddrs: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    hardware: str | None = None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class CameraFinding:
    """Suspicious or confirmed camera host found on the local LAN."""

    ip: str
    mac: str | None
    vendor: str | None
    label: str | None
    confidence: str  # "high" | "medium"
    open_ports: tuple[int, ...] = ()
    onvif: OnvifCamera | None = None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WifiCameraFinding:
    """Suspicious nearby Wi-Fi AP (spy-cam direct-AP SSID or close hidden AP)."""

    ssid: str | None
    bssid: str | None
    rssi_dbm: int | None
    channel: int | None
    security: str | None
    confidence: str  # "high" | "medium"
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CheckupReport:
    """Complete result of one explicit ``diting checkup`` sweep."""

    timestamp: datetime
    verdict: str  # "clear" | "findings"
    lan_hosts_scanned: int
    wifi_aps_scanned: int
    onvif_devices: tuple[OnvifCamera, ...]
    lan_findings: tuple[CameraFinding, ...]
    wifi_findings: tuple[WifiCameraFinding, ...]
    ports_probed: bool
    wifi_probed: bool
    errors: tuple[str, ...] = ()
    limitations: tuple[str, ...] = PHYSICAL_LIMITATIONS


# ---------- ONVIF WS-Discovery (pure wire helpers + async probe) ----------


def build_onvif_probe_packet(message_id: str | None = None) -> bytes:
    """Build a standard WS-Discovery SOAP Probe for ONVIF NVT devices."""
    mid = message_id or f"uuid:{uuid.uuid4()}"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        "<e:Header>"
        f"<w:MessageID>{mid}</w:MessageID>"
        "<w:To e:mustUnderstand=\"true\">"
        "urn:schemas-xmlsoap-org:ws:2005:04:discovery"
        "</w:To>"
        "<w:Action a:mustUnderstand=\"true\" "
        'xmlns:a="http://www.w3.org/2003/05/soap-envelope">'
        "http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe"
        "</w:Action>"
        "</e:Header>"
        "<e:Body>"
        "<d:Probe>"
        "<d:Types>dn:NetworkVideoTransmitter</d:Types>"
        "</d:Probe>"
        "</e:Body>"
        "</e:Envelope>"
    )
    return xml.encode("utf-8")


def _local_tag(tag: str) -> str:
    """Strip XML namespace URI from ``{ns}LocalName``."""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _extract_onvif_scope_value(scopes: tuple[str, ...], key: str) -> str | None:
    """Extract ``onvif://www.onvif.org/<key>/<value>`` from WS-Discovery scopes."""
    needle = f"/{key}/"
    for scope in scopes:
        idx = scope.lower().find(needle.lower())
        if idx >= 0:
            raw = scope[idx + len(needle) :].strip()
            if raw:
                return urllib.parse.unquote(raw)
    return None


def parse_onvif_probe_match(
    xml_bytes: bytes | str,
    source_ip: str,
) -> OnvifCamera | None:
    """Parse an ONVIF WS-Discovery ProbeMatches SOAP response.

    Fail-soft: returns ``None`` for malformed XML, DTD/entity payloads, or
    non-ONVIF WS-Discovery responders (e.g. WSD printers / Windows hosts on
    shared UDP 3702).
    """
    if not xml_bytes or not source_ip:
        return None
    raw_bytes = (
        xml_bytes
        if isinstance(xml_bytes, (bytes, bytearray))
        else xml_bytes.encode("utf-8", errors="replace")
    )
    if len(raw_bytes) > _ONVIF_MAX_XML_BYTES:
        return None
    lowered = raw_bytes.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        return None
    try:
        parser = ET.XMLParser()
        expat_parser = getattr(parser, "parser", None)
        if expat_parser is not None:
            def _forbid_entity(*_args: object) -> None:
                raise ValueError("XML entity declarations are disallowed")
            expat_parser.EntityDeclHandler = _forbid_entity
        root = ET.fromstring(raw_bytes, parser=parser)
    except (ET.ParseError, ValueError):
        return None

    xaddrs: list[str] = []
    types: list[str] = []
    scopes: list[str] = []
    found_match = False

    for elem in root.iter():
        lname = _local_tag(elem.tag)
        if lname in ("ProbeMatch", "ProbeMatches"):
            found_match = True
        elif lname == "XAddrs" and elem.text:
            xaddrs.extend(tok for tok in elem.text.split() if tok)
        elif lname == "Types" and elem.text:
            types.extend(tok for tok in elem.text.split() if tok)
        elif lname == "Scopes" and elem.text:
            scopes.extend(tok for tok in elem.text.split() if tok)

    if not found_match and not xaddrs and not types:
        return None

    # UDP 3702 is shared with WSD printers and Windows Function Discovery;
    # require explicit ONVIF / NetworkVideoTransmitter evidence before treating
    # a responder as an IP camera.
    evidence_blob = " ".join((*types, *scopes, *xaddrs)).lower()
    if not any(n in evidence_blob for n in _ONVIF_EVIDENCE_NEEDLES):
        return None

    scopes_tuple = tuple(dict.fromkeys(scopes))
    types_tuple = tuple(dict.fromkeys(types))
    xaddrs_tuple = tuple(dict.fromkeys(xaddrs))
    return OnvifCamera(
        ip=source_ip,
        xaddrs=xaddrs_tuple,
        types=types_tuple,
        scopes=scopes_tuple,
        hardware=_extract_onvif_scope_value(scopes_tuple, "hardware"),
        name=_extract_onvif_scope_value(scopes_tuple, "name"),
    )


async def probe_onvif_ws_discovery(
    timeout_s: float = _DEFAULT_ONVIF_TIMEOUT_S,
) -> list[OnvifCamera]:
    """Broadcast one ONVIF WS-Discovery UDP multicast probe and collect replies.

    Fail-soft: returns ``[]`` if multicast or UDP sockets are unavailable.
    """
    loop = asyncio.get_running_loop()
    found: dict[str, OnvifCamera] = {}

    class _OnvifProtocol(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            ip = addr[0]
            cam = parse_onvif_probe_match(data, ip)
            if cam is not None:
                found[ip] = cam

        def error_received(self, exc: Exception) -> None:
            pass

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        except OSError:
            pass
        sock.setblocking(False)
        sock.bind(("0.0.0.0", 0))
    except OSError:
        sock.close()
        return []

    transport = None
    try:
        transport, _ = await loop.create_datagram_endpoint(
            _OnvifProtocol,
            sock=sock,
        )
        packet = build_onvif_probe_packet()
        transport.sendto(packet, (ONVIF_MCAST_ADDR, ONVIF_PORT))
        await asyncio.sleep(max(0.2, timeout_s))
    except OSError:
        return []
    finally:
        if transport is not None:
            transport.close()
        else:
            sock.close()

    return sorted(found.values(), key=lambda c: c.ip)


# ---------- bounded camera TCP port probing ----------


async def _check_tcp_port(ip: str, port: int, timeout_s: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port),
            timeout=timeout_s,
        )
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=0.1)
    except Exception:  # noqa: BLE001
        pass
    return True


async def probe_camera_ports(
    ip: str,
    ports: tuple[int, ...] = CAMERA_TCP_PORTS,
    timeout_s: float = _DEFAULT_PORT_TIMEOUT_S,
) -> tuple[int, ...]:
    """Probe a single LAN IP for common camera TCP ports. Fail-soft."""
    if not ip or not ports:
        return ()
    results = await asyncio.gather(
        *(_check_tcp_port(ip, p, timeout_s) for p in ports),
        return_exceptions=True,
    )
    open_ports = [
        port for port, ok in zip(ports, results, strict=True) if ok is True
    ]
    return tuple(open_ports)


# ---------- LAN & Wi-Fi camera assessment (pure scoring) ----------


def _format_port_list(ports: tuple[int, ...]) -> str:
    return ", ".join(
        f"{p} ({_PORT_LABELS[p]})" if p in _PORT_LABELS else str(p)
        for p in ports
    )


def _best_host_label(host: LANHost) -> str | None:
    return (
        host.bonjour_name
        or host.upnp_friendly_name
        or host.hostname
        or host.nbns_name
        or host.vendor
    )


def assess_lan_host_camera(
    host: LANHost,
    *,
    open_ports: tuple[int, ...] = (),
    onvif: OnvifCamera | None = None,
) -> CameraFinding | None:
    """Evaluate a single ``LANHost`` for IP-camera indicators.

    Returns ``None`` when no camera evidence is present. Gateways and the local
    machine are skipped unless they explicitly answered ONVIF WS-Discovery.
    """
    if (host.is_self or host.is_gateway) and onvif is None:
        return None

    reasons: list[str] = []
    has_vendor_or_banner = False

    if onvif is not None:
        detail = onvif.hardware or onvif.name
        if detail:
            reasons.append(f"ONVIF WS-Discovery ({detail})")
        else:
            reasons.append("ONVIF WS-Discovery (NetworkVideoTransmitter)")

    if open_ports:
        strong_ports = tuple(p for p in open_ports if p in _STRONG_CAMERA_PORTS)
    else:
        strong_ports = ()

    vendor_blob = " ".join(
        filter(None, (host.vendor_raw, host.vendor))
    )
    if host.device_class == "camera" or is_camera_vendor(vendor_blob):
        has_vendor_or_banner = True
        reasons.append(f"camera vendor OUI ({host.vendor or host.vendor_raw})")

    upnp_blob = " ".join(
        filter(None, (host.upnp_server, host.upnp_friendly_name, host.upnp_model))
    ).lower()
    if upnp_blob and any(n in upnp_blob for n in _CAMERA_UPNP_NEEDLES):
        has_vendor_or_banner = True
        banner = host.upnp_model or host.upnp_friendly_name or host.upnp_server
        reasons.append(f"UPnP camera signature ({banner})")

    name_blob = " ".join(
        filter(None, (host.hostname, host.bonjour_name, host.nbns_name))
    ).lower()
    if name_blob and any(n in name_blob for n in _CAMERA_NAME_NEEDLES):
        has_vendor_or_banner = True
        label = host.bonjour_name or host.hostname or host.nbns_name
        reasons.append(f"camera hostname/Bonjour clue ({label})")

    bonjour_blob = " ".join(host.bonjour_services or ()).lower()
    if "camera" in bonjour_blob or "rtsp" in bonjour_blob or "onvif" in bonjour_blob:
        has_vendor_or_banner = True
        reasons.append("Bonjour camera/stream service")

    # Generic port 8000 alone (common HTTP dev/admin port) does not trigger a
    # finding unless corroborated by a strong camera port, ONVIF, or camera
    # vendor/UPnP/Bonjour/hostname evidence.
    if open_ports and (strong_ports or onvif is not None or has_vendor_or_banner):
        reasons.append(f"camera ports open: {_format_port_list(open_ports)}")

    if not reasons:
        return None

    stream_ports_open = [p for p in open_ports if p in _STREAM_TCP_PORTS]
    if (
        onvif is not None
        or (open_ports and has_vendor_or_banner)
        or len(stream_ports_open) >= 2
    ):
        confidence = "high"
    else:
        confidence = "medium"

    return CameraFinding(
        ip=host.ip,
        mac=host.mac,
        vendor=host.vendor,
        label=_best_host_label(host),
        confidence=confidence,
        open_ports=tuple(sorted(open_ports)),
        onvif=onvif,
        reasons=tuple(reasons),
    )


def _physical_ap_radio_key(
    bssid: str | None, channel: int | None,
) -> tuple[str, int] | None:
    """Return `(bssid_11_hex, channel)` grouping virtual APs (VAPs) that share
    one physical multi-SSID radio (e.g. enterprise/hotel APs broadcasting
    several named SSIDs plus one hidden management/mesh VAP on the same
    channel and `/44` BSSID block)."""
    if not bssid or channel is None:
        return None
    hex_digits = bssid.replace(":", "").replace("-", "").lower()
    if len(hex_digits) != 12:
        return None
    return (hex_digits[:11], channel)


def assess_wifi_ap_spycam(ap: ScanResult) -> WifiCameraFinding | None:
    """Evaluate a nearby Wi-Fi ``ScanResult`` for spy-camera AP signatures.

    macOS CoreWLAN redacts BOTH ``ssid`` and ``bssid`` to ``None`` when
    Location Services is not granted — those redacted records are NOT hidden
    SSIDs and must abstain so nearby routers are never falsely flagged.
    """
    if ap.ssid is None and ap.bssid is None:
        return None
    ssid = (ap.ssid or "").strip()
    reasons: list[str] = []
    confidence: str | None = None

    if ssid:
        for pattern, label in _SPYCAM_SSID_PATTERNS:
            if pattern.match(ssid):
                reasons.append(f"matches spy-camera AP pattern ({label})")
                confidence = "high"
                break
    else:
        if ap.rssi_dbm is not None and ap.rssi_dbm >= _CLOSE_HIDDEN_AP_RSSI_DBM:
            reasons.append(
                f"hidden SSID at very close range ({ap.rssi_dbm} dBm >= "
                f"{_CLOSE_HIDDEN_AP_RSSI_DBM} dBm)"
            )
            confidence = "medium"

    if not reasons or confidence is None:
        return None

    return WifiCameraFinding(
        ssid=ssid or None,
        bssid=ap.bssid,
        rssi_dbm=ap.rssi_dbm,
        channel=ap.channel,
        security=ap.security,
        confidence=confidence,
        reasons=tuple(reasons),
    )


# ---------- end-to-end runner + serializer ----------


def _rank_confidence(confidence: str) -> int:
    return 0 if confidence == "high" else 1


async def _collect_lan_hosts(duration_s: float) -> tuple[list[LANHost], str | None]:
    """Run one bounded LAN sweep using ``LANInventoryPoller``."""
    from .cli import _backend
    from .lan import LANInventoryPoller

    try:
        conn = _backend.get_wifi_backend()().get_connection()
    except Exception as exc:  # noqa: BLE001
        return [], f"LAN unavailable: {exc}"
    if conn is None or not conn.router_ip or not conn.ip_address:
        return [], "LAN unavailable: not associated to an IPv4 Wi-Fi network"

    poller = LANInventoryPoller(
        connection_provider=lambda: conn,
        active_probe_enabled=True,
        upnp_fetch_enabled=True,
    )
    hosts: list[LANHost] = []

    async def _consume() -> None:
        async for update in poller.events():
            hosts[:] = list(update.hosts)
            break

    timed_out = False
    task = asyncio.create_task(_consume(), name="checkup-lan")
    try:
        await asyncio.wait_for(task, timeout=max(3.0, duration_s))
    except asyncio.TimeoutError:
        timed_out = True
    finally:
        try:
            poller.stop()
        except Exception:  # noqa: BLE001
            pass
    if timed_out and not hosts:
        partial = list(getattr(poller, "_state", {}).values())
        if partial:
            return (
                partial,
                f"LAN sweep timed out after {duration_s:g}s (inspected {len(partial)} partial host(s))",
            )
        return (
            [],
            f"LAN sweep timed out after {duration_s:g}s — re-run with a larger --duration",
        )
    return hosts, None


def _collect_wifi_aps() -> tuple[list[ScanResult], str | None]:
    """Run one Wi-Fi scan via ``diting-tianer`` helper."""
    from . import _helper

    binary = _helper.find_helper()
    if binary is None:
        return [], "Wi-Fi scan unavailable: diting-tianer helper not found"
    try:
        results, _iface = _helper.scan(binary)
    except Exception as exc:  # noqa: BLE001
        return [], f"Wi-Fi scan unavailable: {exc}"
    return results, None


async def run_room_checkup(
    *,
    include_wifi: bool = True,
    include_ports: bool = True,
    timeout_s: float = _DEFAULT_ONVIF_TIMEOUT_S,
    lan_duration_s: float = 20.0,
    lan_hosts: list[LANHost] | None = None,
    wifi_aps: list[ScanResult] | None = None,
    onvif_devices: list[OnvifCamera] | None = None,
    port_prober=None,
) -> CheckupReport:
    """Execute one explicit room privacy / hidden-camera checkup.

    Optional ``lan_hosts``, ``wifi_aps``, ``onvif_devices``, and ``port_prober``
    arguments allow deterministic offline testing without touching real sockets
    or CoreWLAN.
    """
    errors: list[str] = []

    async def _get_lan() -> tuple[list[LANHost], str | None]:
        if lan_hosts is not None:
            return list(lan_hosts), None
        return await _collect_lan_hosts(lan_duration_s)

    async def _get_onvif() -> list[OnvifCamera]:
        if onvif_devices is not None:
            return list(onvif_devices)
        return await probe_onvif_ws_discovery(timeout_s=timeout_s)

    async def _get_wifi() -> tuple[list[ScanResult], str | None]:
        if not include_wifi:
            return [], None
        if wifi_aps is not None:
            return list(wifi_aps), None
        return await asyncio.to_thread(_collect_wifi_aps)

    (hosts, lan_err), onvif_list, (wifi_list, wifi_err) = await asyncio.gather(
        _get_lan(),
        _get_onvif(),
        _get_wifi(),
    )
    if lan_err:
        errors.append(lan_err)
    if wifi_err:
        errors.append(wifi_err)
    onvif_by_ip = {c.ip: c for c in onvif_list}

    # Probe camera TCP ports only when explicitly enabled, bounded concurrency.
    open_ports_by_ip: dict[str, tuple[int, ...]] = {}
    if include_ports and hosts:
        sem = asyncio.Semaphore(_PORT_CONCURRENCY)
        prober = port_prober or probe_camera_ports

        async def _probe_host(ip: str) -> tuple[str, tuple[int, ...]]:
            async with sem:
                ports = await prober(ip)
                return ip, tuple(ports)

        targets = [
            h.ip
            for h in hosts
            if h.ip and not h.is_self and not h.is_gateway
        ]
        if targets:
            probed = await asyncio.gather(
                *(_probe_host(ip) for ip in targets),
                return_exceptions=True,
            )
            for item in probed:
                if isinstance(item, tuple):
                    ip, ports = item
                    if ports:
                        open_ports_by_ip[ip] = ports

    lan_findings: list[CameraFinding] = []
    seen_ips: set[str] = set()
    for host in hosts:
        seen_ips.add(host.ip)
        finding = assess_lan_host_camera(
            host,
            open_ports=open_ports_by_ip.get(host.ip, ()),
            onvif=onvif_by_ip.get(host.ip),
        )
        if finding is not None:
            lan_findings.append(finding)

    # Also surface ONVIF responders that were not yet in the ARP snapshot.
    for cam in onvif_list:
        if cam.ip in seen_ips:
            continue
        detail = cam.hardware or cam.name
        reason = (
            f"ONVIF WS-Discovery ({detail})"
            if detail
            else "ONVIF WS-Discovery (NetworkVideoTransmitter)"
        )
        lan_findings.append(
            CameraFinding(
                ip=cam.ip,
                mac=None,
                vendor=None,
                label=cam.name or cam.hardware,
                confidence="high",
                open_ports=open_ports_by_ip.get(cam.ip, ()),
                onvif=cam,
                reasons=(reason,),
            )
        )

    lan_findings.sort(key=lambda f: (_rank_confidence(f.confidence), f.ip))

    wifi_findings: list[WifiCameraFinding] = []
    if include_wifi:
        if wifi_list and all(
            ap.ssid is None and ap.bssid is None for ap in wifi_list
        ):
            errors.append(
                "Wi-Fi SSIDs redacted by macOS Location Services — run "
                "'diting setup' to grant permission for spy-camera AP detection"
            )
        named_ssids_by_radio: dict[tuple[str, int], set[str]] = {}
        for ap in wifi_list:
            clean_ssid = (ap.ssid or "").strip()
            if not clean_ssid:
                continue
            rkey = _physical_ap_radio_key(ap.bssid, ap.channel)
            if rkey is not None:
                named_ssids_by_radio.setdefault(rkey, set()).add(clean_ssid)
        for ap in wifi_list:
            if not (ap.ssid or "").strip():
                rkey = _physical_ap_radio_key(ap.bssid, ap.channel)
                if rkey is not None and len(named_ssids_by_radio.get(rkey, ())) >= 2:
                    # Co-located hidden VAP on a multi-SSID enterprise/mesh
                    # radio — not a standalone spy-camera AP.
                    continue
            wf = assess_wifi_ap_spycam(ap)
            if wf is not None:
                wifi_findings.append(wf)
        wifi_findings.sort(
            key=lambda f: (
                _rank_confidence(f.confidence),
                -(f.rssi_dbm if f.rssi_dbm is not None else -120),
            )
        )

    verdict = "findings" if (lan_findings or wifi_findings) else "clear"
    return CheckupReport(
        timestamp=datetime.now(timezone.utc),
        verdict=verdict,
        lan_hosts_scanned=len(hosts),
        wifi_aps_scanned=len(wifi_list),
        onvif_devices=tuple(onvif_list),
        lan_findings=tuple(lan_findings),
        wifi_findings=tuple(wifi_findings),
        ports_probed=include_ports,
        wifi_probed=include_wifi,
        errors=tuple(errors),
        limitations=PHYSICAL_LIMITATIONS,
    )


def report_to_dict(report: CheckupReport) -> dict[str, Any]:
    """Serialize a ``CheckupReport`` to stable English JSON keys."""
    return {
        "timestamp": report.timestamp.astimezone(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "verdict": report.verdict,
        "lan_hosts_scanned": report.lan_hosts_scanned,
        "wifi_aps_scanned": report.wifi_aps_scanned,
        "ports_probed": report.ports_probed,
        "wifi_probed": report.wifi_probed,
        "onvif_devices": [
            {
                "ip": c.ip,
                "xaddrs": list(c.xaddrs),
                "types": list(c.types),
                "scopes": list(c.scopes),
                "hardware": c.hardware,
                "name": c.name,
            }
            for c in report.onvif_devices
        ],
        "lan_findings": [
            {
                "ip": f.ip,
                "mac": f.mac,
                "vendor": f.vendor,
                "label": f.label,
                "confidence": f.confidence,
                "open_ports": list(f.open_ports),
                "onvif": (
                    {
                        "ip": f.onvif.ip,
                        "xaddrs": list(f.onvif.xaddrs),
                        "hardware": f.onvif.hardware,
                        "name": f.onvif.name,
                    }
                    if f.onvif is not None
                    else None
                ),
                "reasons": list(f.reasons),
            }
            for f in report.lan_findings
        ],
        "wifi_findings": [
            {
                "ssid": f.ssid,
                "bssid": f.bssid,
                "rssi_dbm": f.rssi_dbm,
                "channel": f.channel,
                "security": f.security,
                "confidence": f.confidence,
                "reasons": list(f.reasons),
            }
            for f in report.wifi_findings
        ],
        "errors": list(report.errors),
        "limitations": list(report.limitations),
    }
