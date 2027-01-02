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

from ._net_probes import check_tcp_port as _check_tcp_port
from ._net_probes import local_tag as _local_tag
from ._net_probes import safe_parse_xml as _safe_parse_xml
from .ble import BLEDevice
from ._ble_uuid import normalize_ble_uuid16 as _normalize_ble_uuid16
from .gateway_audit import (
    GatewayAuditReport,
    gateway_audit_to_dict,
    run_gateway_audit,
)
from .lan import LANHost
from .lan_classify import is_camera_vendor
from .models import ScanResult

ONVIF_MCAST_ADDR = "239.255.255.250"
ONVIF_PORT = 3702

# Camera-associated TCP ports:
#   554   — RTSP
#   8554  — alternate RTSP
#   1935  — RTMP
#   8000  — Hikvision / generic IP camera SDK/HTTP (corroborated-only)
#   8080  — alternate HTTP / ONVIF web admin (corroborated-only)
#   8899  — ONVIF / white-label IPC management (corroborated-only)
#   10554 — alternate RTSP stream
#   34567 — Xiongmai / white-label IPC media port
#   37777 — Dahua / Xiongmai DVR/IPC media port
CAMERA_TCP_PORTS: tuple[int, ...] = (
    554, 8554, 1935, 8000, 8080, 8899, 10554, 34567, 37777,
)
_STREAM_TCP_PORTS: frozenset[int] = frozenset({554, 8554, 1935, 10554})
# Ports that are strongly camera-specific even without a vendor/banner clue.
# Generic web/admin ports (8000, 8080, 8899) only count when corroborated by a
# verified HTTP/RTSP camera banner, ONVIF, strong camera port, or camera vendor.
_STRONG_CAMERA_PORTS: frozenset[int] = frozenset(
    {554, 8554, 1935, 10554, 34567, 37777}
)
_RTSP_BANNER_PORTS: tuple[int, ...] = (554, 8554, 10554)
_HTTP_BANNER_PORTS: tuple[int, ...] = (80, 8000, 8080, 8899)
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
    8080: "HTTP-alt",
    8899: "ONVIF-alt",
    10554: "RTSP-alt",
    34567: "Xiongmai-IPC",
    37777: "DVR/IPC",
}

_HTTP_CAMERA_BANNER_NEEDLES: tuple[str, ...] = (
    "ip camera",
    "ipcamera",
    "ipcam",
    "ip-cam",
    "netcam",
    "netsurveillance",
    "webcam",
    "hikvision",
    "dahua",
    "reolink",
    "ezviz",
    "foscam",
    "amcrest",
    "axis",
    "onvif",
    "v380",
    "tapo c",
    "tapo-c",
    "wyze",
    "dvr",
    "nvr",
    "cctv",
    "app-webs",
    "dnvrs-webs",
)
_HTTP_CAMERA_BANNER_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(n) for n in _HTTP_CAMERA_BANNER_NEEDLES) + r")\b",
    re.IGNORECASE,
)
_RE_HTML_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_RE_HTTP_SERVER = re.compile(r"^server:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_RE_HTTP_AUTH = re.compile(
    r"^www-authenticate:\s*(.+)$", re.IGNORECASE | re.MULTILINE
)
_RE_BLE_SPYCAM_NAME = re.compile(
    r"^(?:IPC[-_]|MV\d{5,}|V380|YCC365|HDWiFiCam|LOOKCAM|HIDVCAM|BVCAM|MYCAM)",
    re.IGNORECASE,
)
_TRACKER_SERVICE_UUIDS: dict[str, tuple[str, str]] = {
    "FD5A": ("Samsung SmartTag", "Samsung SmartTag tracker service (FD5A)"),
    "FEED": ("Tile tracker", "Tile tracker service (FEED)"),
    "FEEC": ("Tile tracker", "Tile tracker service (FEEC)"),
    "FE33": ("Chipolo tracker", "Chipolo tracker service (FE33)"),
    "FE65": ("Chipolo tracker", "Chipolo tracker service (FE65)"),
    "FD44": ("Apple Find My tracker", "Apple Find My service (FD44)"),
}

_NON_TRACKER_APPLE_TOKENS: tuple[str, ...] = (
    "airpods",
    "beats",
    "iphone",
    "ipad",
    "mac",
    "watch",
    "homepod",
)


def _is_apple_find_my_separated(mhex: str) -> bool:
    """Return True only for separated/offline Apple Find My / AirTag beacons.

    Apple Continuity type ``0x12`` uses two distinct lengths:
    - ``len == 2`` (``4c001202...``): nearby/maintained heartbeat emitted by
      every everyday Apple device (iPhone, Mac, AirPods, owned AirTag).
    - ``len >= 21`` (typically ``0x19`` = 25 bytes, ``4c001219...``): offline /
      separated Find My / AirTag tracker beacon.
    Compound frames that also carry ``0x07`` (AirPods/Beats Proximity Pairing)
    are never trackers.
    """
    if not mhex.startswith("4c00") or len(mhex) < 8:
        return False
    try:
        raw = bytes.fromhex(mhex)
    except ValueError:
        return False
    if len(raw) < 4:
        return False
    pos = 2
    found_separated = False
    while pos + 1 < len(raw):
        st = raw[pos]
        ln = raw[pos + 1]
        if st == 0x07:
            return False
        if st == 0x12 and ln >= 21:
            # Apple Find My 0x12 status byte (first byte of TLV value):
            # bits 4..5 identify device class: 1=AirTag, 2=Find My accessory,
            # 3=AirPods. Skip AirPods so the user's own AirPods case on their
            # desk is not flagged as a stalking tracker.
            if pos + 2 < len(raw):
                device_kind = (raw[pos + 2] >> 4) & 0x03
                if device_kind == 3:
                    return False
            found_separated = True
        next_pos = pos + 2 + ln
        if next_pos > len(raw):
            break
        pos = next_pos
    return found_separated


def _is_apple_find_my_airpods(mhex: str) -> bool:
    """True when Apple Continuity 0x12 payload's status byte marks AirPods (kind 3)."""
    if not mhex or not mhex.startswith("4c00"):
        return False
    try:
        raw = bytes.fromhex(mhex)
    except ValueError:
        return False
    if len(raw) < 4:
        return False
    pos = 2
    while pos + 1 < len(raw):
        st = raw[pos]
        ln = raw[pos + 1]
        if st == 0x12 and ln >= 21 and pos + 2 < len(raw):
            if ((raw[pos + 2] >> 4) & 0x03) == 3:
                return True
        next_pos = pos + 2 + ln
        if next_pos > len(raw):
            break
        pos = next_pos
    return False


def _has_google_fmdn_service_data(device: BLEDevice) -> bool:
    """True when ``FEAA`` service data carries a Google FMDN frame (0x40/0x41)."""
    for raw_u, hex_val in (device.service_data or ()):
        if _normalize_ble_uuid16(raw_u) != "FEAA":
            continue
        clean = (hex_val or "").replace(" ", "")
        if len(clean) < 2:
            continue
        try:
            frame_type = int(clean[:2], 16)
        except ValueError:
            continue
        if frame_type in (0x40, 0x41):
            return True
    return False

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
    "tapo c",
    "tapo-c",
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
    "tapo c",
    "tapo-c",
    "onvif",
    "nvr",
    "dvr",
    "cctv",
)

_AIRPLAY_RTSP_NEEDLES: tuple[str, ...] = (
    "airtunes",
    "airplay",
    "shairport",
)

_NON_CAMERA_PORT_554_CLASSES: frozenset[str] = frozenset({
    "speaker",
    "tv",
    "laptop",
    "desktop",
    "phone",
    "tablet",
    "printer",
})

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
    known_device: bool = False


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
class BleSurveillanceFinding:
    """Nearby BLE personal tracker (AirTag/SmartTag/Tile) or BLE spy-cam beacon."""

    identifier: str
    category: str  # "tracker" | "camera"
    label: str
    vendor: str | None
    rssi_dbm: int | None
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
    ble_devices_scanned: int = 0
    ble_findings: tuple[BleSurveillanceFinding, ...] = ()
    ble_probed: bool = False
    gateway_audit: GatewayAuditReport | None = None
    gateway_probed: bool = False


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
    root = _safe_parse_xml(xml_bytes, max_bytes=_ONVIF_MAX_XML_BYTES)
    if root is None:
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


# ---------- read-only RTSP / HTTP camera banner verification ----------


def _is_airplay_rtsp_text(raw: bytes | str | None) -> bool:
    """Return True when an RTSP banner belongs to AirPlay / RAOP audio/video
    receivers (`AirTunes`, `AirPlay`, `Shairport`) rather than an IP camera."""
    if not raw:
        return False
    text = (
        raw.decode("utf-8", errors="replace")
        if isinstance(raw, (bytes, bytearray))
        else str(raw)
    ).lower()
    return any(tok in text for tok in _AIRPLAY_RTSP_NEEDLES)


def parse_rtsp_options_banner(raw: bytes | str) -> str | None:
    """Parse an ``OPTIONS * RTSP/1.0`` response into a concise banner string.

    Returns ``None`` when the response is not an RTSP reply or belongs to an
    AirPlay / RAOP receiver (``AirTunes``, ``AirPlay``, ``Shairport``).
    Never raises.
    """
    if not raw:
        return None
    text = (
        raw.decode("utf-8", errors="replace")
        if isinstance(raw, (bytes, bytearray))
        else str(raw)
    )
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    status = lines[0]
    if not status.upper().startswith("RTSP/"):
        return None
    if _is_airplay_rtsp_text(text):
        return None
    server = ""
    public = ""
    for line in lines[1:]:
        low = line.lower()
        if low.startswith("server:"):
            server = line.split(":", 1)[1].strip()
        elif low.startswith("public:"):
            public = line.split(":", 1)[1].strip()
    detail = server or public
    if detail:
        detail = detail[:48].strip()
        return f"{status} ({detail})"
    return status[:64]


def parse_http_camera_banner(raw: bytes | str) -> str | None:
    """Extract a camera-identifying HTTP ``<title>``, ``WWW-Authenticate``, or
    ``Server`` banner from a bounded read-only HTTP response.

    Returns ``None`` when no camera signature is present. Never raises.
    """
    if not raw:
        return None
    text = (
        raw.decode("utf-8", errors="replace")
        if isinstance(raw, (bytes, bytearray))
        else str(raw)
    )[:8192]
    candidates: list[tuple[str, str]] = []
    m_title = _RE_HTML_TITLE.search(text)
    if m_title:
        title = " ".join(m_title.group(1).split())
        if title:
            candidates.append(("title", title))
    m_auth = _RE_HTTP_AUTH.search(text)
    if m_auth:
        auth = m_auth.group(1).strip()
        if auth:
            candidates.append(("auth", auth))
    m_srv = _RE_HTTP_SERVER.search(text)
    if m_srv:
        srv = m_srv.group(1).strip()
        if srv:
            candidates.append(("server", srv))

    for kind, value in candidates:
        if _HTTP_CAMERA_BANNER_RE.search(value):
            snippet = value[:64].strip()
            return f"{kind}: {snippet}"
    return None


async def _probe_rtsp_options_raw(
    ip: str,
    port: int = 554,
    timeout_s: float = 0.8,
) -> bytes:
    """Send one read-only ``OPTIONS * RTSP/1.0`` request and return raw reply bytes."""
    if not ip or port <= 0:
        return b""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port),
            timeout=timeout_s,
        )
    except (OSError, asyncio.TimeoutError):
        return b""
    try:
        req = (
            b"OPTIONS * RTSP/1.0\r\n"
            b"CSeq: 1\r\n"
            b"User-Agent: diting-checkup\r\n\r\n"
        )
        writer.write(req)
        await asyncio.wait_for(writer.drain(), timeout=timeout_s)
        chunks: list[bytes] = []
        total = 0
        deadline = asyncio.get_running_loop().time() + timeout_s
        while total < 1024:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            chunk = await asyncio.wait_for(
                reader.read(1024 - total),
                timeout=remaining,
            )
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if b"\r\n\r\n" in b"".join(chunks):
                break
        return b"".join(chunks)
    except (OSError, asyncio.TimeoutError):
        return b""
    finally:
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=0.1)
        except Exception:  # noqa: BLE001
            pass


async def probe_rtsp_options(
    ip: str,
    port: int = 554,
    timeout_s: float = 0.8,
) -> str | None:
    """Send a single read-only ``OPTIONS * RTSP/1.0`` request. Fail-soft."""
    raw = await _probe_rtsp_options_raw(ip, port=port, timeout_s=timeout_s)
    return parse_rtsp_options_banner(raw)


async def probe_http_camera_banner(
    ip: str,
    port: int = 80,
    timeout_s: float = 0.8,
) -> str | None:
    """Send a bounded read-only ``GET / HTTP/1.0`` and check for camera banners."""
    if not ip or port <= 0:
        return None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port),
            timeout=timeout_s,
        )
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        req = (
            f"GET / HTTP/1.0\r\n"
            f"Host: {ip}\r\n"
            f"User-Agent: diting-checkup\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii", errors="replace")
        writer.write(req)
        await asyncio.wait_for(writer.drain(), timeout=timeout_s)
        chunks: list[bytes] = []
        total = 0
        deadline = asyncio.get_running_loop().time() + timeout_s
        while total < 4096:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            chunk = await asyncio.wait_for(
                reader.read(4096 - total),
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
    return parse_http_camera_banner(raw)


async def probe_host_banners(
    ip: str,
    open_ports: tuple[int, ...],
    timeout_s: float = 0.8,
) -> tuple[str | None, str | None]:
    """Run read-only RTSP/HTTP banner verification concurrently on open ports."""

    async def _rtsp() -> str | None:
        for port in _RTSP_BANNER_PORTS:
            if port in open_ports:
                raw = await _probe_rtsp_options_raw(
                    ip, port=port, timeout_s=timeout_s,
                )
                if _is_airplay_rtsp_text(raw):
                    return "__AIRPLAY_RTSP__"
                banner = parse_rtsp_options_banner(raw)
                if banner:
                    return banner
        return None

    async def _http() -> str | None:
        # Check open HTTP camera ports plus port 80 (which is intentionally
        # excluded from CAMERA_TCP_PORTS so generic web servers aren't flagged
        # by open port alone, yet camera web UIs on port 80 still get banner-verified).
        ports_to_check = [p for p in _HTTP_BANNER_PORTS if p in open_ports]
        if 80 not in ports_to_check:
            ports_to_check.append(80)
        for port in ports_to_check:
            banner = await probe_http_camera_banner(
                ip, port=port, timeout_s=timeout_s
            )
            if banner:
                return banner
        return None

    rtsp_banner, http_banner = await asyncio.gather(_rtsp(), _http())
    return rtsp_banner, http_banner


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
    rtsp_banner: str | None = None,
    http_banner: str | None = None,
) -> CameraFinding | None:
    """Evaluate a single ``LANHost`` for IP-camera indicators.

    Returns ``None`` when no camera evidence is present. Gateways and the local
    machine are skipped unless they explicitly answered ONVIF WS-Discovery.
    """
    if (host.is_self or host.is_gateway) and onvif is None:
        return None

    reasons: list[str] = []
    has_vendor_or_banner = False

    airplay_rtsp = (
        rtsp_banner == "__AIRPLAY_RTSP__"
        or _is_airplay_rtsp_text(rtsp_banner)
    )
    clean_rtsp_banner = None if airplay_rtsp else rtsp_banner
    effective_open_ports = (
        tuple(p for p in open_ports if p != 554)
        if airplay_rtsp
        else tuple(open_ports)
    )

    if onvif is not None:
        detail = onvif.hardware or onvif.name
        if detail:
            reasons.append(f"ONVIF WS-Discovery ({detail})")
        else:
            reasons.append("ONVIF WS-Discovery (NetworkVideoTransmitter)")

    if clean_rtsp_banner:
        has_vendor_or_banner = True
        reasons.append(f"RTSP OPTIONS confirmed ({clean_rtsp_banner})")

    if http_banner:
        has_vendor_or_banner = True
        reasons.append(f"HTTP camera banner ({http_banner})")

    if effective_open_ports:
        strong_ports = tuple(
            p for p in effective_open_ports if p in _STRONG_CAMERA_PORTS
        )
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

    # Port 554 (RTSP) is also used by Apple AirPlay / RAOP receivers on speakers,
    # TVs, Macs, phones, tablets, and printers. When TCP 554 is the ONLY strong
    # port on a positively classified non-camera device (with no ONVIF, camera
    # banner, or camera vendor/UPnP/name clue), abstain to prevent false positives.
    host_cls = (host.device_class or "").strip().lower()
    has_airplay_bonjour = (
        "airplay" in bonjour_blob
        or "raop" in bonjour_blob
        or "airtunes" in bonjour_blob
    )
    if (
        strong_ports == (554,)
        and onvif is None
        and not has_vendor_or_banner
        and (host_cls in _NON_CAMERA_PORT_554_CLASSES or has_airplay_bonjour)
    ):
        return None

    # Generic web/admin ports (8000, 8080, 8899) alone do not trigger a
    # finding unless corroborated by a strong camera port, verified RTSP/HTTP
    # camera banner, ONVIF, or camera vendor/UPnP/Bonjour/hostname evidence.
    if effective_open_ports and (
        strong_ports or onvif is not None or has_vendor_or_banner
    ):
        reasons.append(
            f"camera ports open: {_format_port_list(effective_open_ports)}"
        )

    if not reasons:
        return None

    stream_ports_open = [
        p for p in effective_open_ports if p in _STREAM_TCP_PORTS
    ]
    if (
        onvif is not None
        or clean_rtsp_banner is not None
        or http_banner is not None
        or (effective_open_ports and has_vendor_or_banner)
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
        open_ports=tuple(sorted(effective_open_ports)),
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


def assess_ble_surveillance(device: BLEDevice) -> BleSurveillanceFinding | None:
    """Evaluate a single ``BLEDevice`` for personal trackers or BLE spy-cams.

    Detects separated/offline Apple AirTag / Find My (`0x004C` type `0x12`
    length >= 21, `FD44`), Samsung SmartTag (`FD5A`), Tile (`FEED`),
    Chipolo (`FE33`), Google Find My Device Network (`FEAA` frame `0x40`/`0x41`),
    helper-classified trackers, and BLE spy-cam setup names. Ignores nearby
    2-byte Apple Find My heartbeats (`4c001202...`), AirPods compound frames,
    and Google Fast Pair (`FE2C`) headphones.
    """
    reasons: list[str] = []
    category: str | None = None
    confidence: str | None = None
    inferred_label: str | None = None

    if getattr(device, "is_connected", False):
        return None
    dev_type = (device.type or "").strip()
    dev_type_low = dev_type.lower()
    dev_class_low = (device.device_class or "").strip().lower()
    dev_name_low = (device.name or "").strip().lower()
    mhex = (device.manufacturer_hex or "").replace(" ", "").lower()
    is_non_tracker_apple = (
        dev_class_low == "audio"
        or _is_apple_find_my_airpods(mhex)
        or any(
            tok in dev_type_low or tok in dev_class_low or tok in dev_name_low
            for tok in _NON_TRACKER_APPLE_TOKENS
        )
    )

    _apple_tracker_match = bool(
        dev_type_low
        and any(tok in dev_type_low for tok in ("airtag", "find my tracker"))
    )
    _other_tracker_match = bool(
        dev_type_low
        and any(
            tok in dev_type_low
            for tok in ("smarttag", "tile", "chipolo", "fmdn", "tracker")
        )
    )
    if (_apple_tracker_match and not is_non_tracker_apple) or (
        _other_tracker_match and not _apple_tracker_match
    ):
        category = "tracker"
        confidence = "high"
        inferred_label = dev_type
        reasons.append(f"BLE tracker signature ({dev_type})")

    if not is_non_tracker_apple and _is_apple_find_my_separated(mhex):
        category = "tracker"
        confidence = "high"
        inferred_label = inferred_label or "Apple AirTag / Find My"
        reasons.append("Apple Find My / AirTag offline beacon (0x004C type 0x12)")

    if _has_google_fmdn_service_data(device):
        category = "tracker"
        confidence = "high"
        inferred_label = inferred_label or "Google Find My tracker"
        reasons.append("Google Find My Device tracker (FEAA)")

    all_uuids: list[str] = list(device.services or ()) + [
        u for u, _ in (device.service_data or ())
    ]
    for raw_u in all_uuids:
        short = _normalize_ble_uuid16(raw_u)
        if short in _TRACKER_SERVICE_UUIDS:
            t_label, t_reason = _TRACKER_SERVICE_UUIDS[short]
            category = "tracker"
            confidence = "high"
            inferred_label = inferred_label or t_label
            if t_reason not in reasons:
                reasons.append(t_reason)

    name = (device.name or "").strip()
    if name and _RE_BLE_SPYCAM_NAME.match(name):
        if category is None:
            category = "camera"
            confidence = (
                "high"
                if device.rssi_dbm is not None and device.rssi_dbm >= -60
                else "medium"
            )
            inferred_label = name
        reasons.append(f"BLE name matches spy-camera pattern ({name})")

    if not reasons or category is None or confidence is None:
        return None

    # Very distant BLE trackers (< -85 dBm, e.g. in an adjacent office or
    # across a corridor wall) stay reported as medium confidence rather than
    # high-confidence in-room alerts.
    if (
        category == "tracker"
        and confidence == "high"
        and device.rssi_dbm is not None
        and device.rssi_dbm < -85
    ):
        confidence = "medium"

    deduped = tuple(dict.fromkeys(reasons))
    label = name or inferred_label or device.vendor or "Unknown tracker"
    return BleSurveillanceFinding(
        identifier=device.identifier,
        category=category,
        label=label,
        vendor=device.vendor,
        rssi_dbm=device.rssi_dbm,
        confidence=confidence,
        reasons=deduped,
    )


# ---------- end-to-end runner + serializer ----------


def _rank_confidence(confidence: str) -> int:
    return 0 if confidence == "high" else 1


async def _collect_lan_hosts(duration_s: float) -> tuple[list[LANHost], str | None]:
    """Run one bounded LAN sweep using ``LANInventoryPoller`` enriched by ``BonjourPoller``."""
    from .cli import _backend
    from .lan import LANInventoryPoller

    try:
        conn = _backend.get_wifi_backend()().get_connection()
    except Exception as exc:  # noqa: BLE001
        return [], f"LAN unavailable: {exc}"
    if conn is None or not conn.router_ip or not conn.ip_address:
        return [], "LAN unavailable: not associated to an IPv4 Wi-Fi network"

    bonjour = None
    try:
        from .mdns import BonjourPoller

        bonjour = BonjourPoller()
    except Exception:  # noqa: BLE001
        bonjour = None

    poller = LANInventoryPoller(
        connection_provider=lambda: conn,
        bonjour_poller=bonjour,
        bonjour_poller_provider=lambda: bonjour,
        active_probe_enabled=True,
        upnp_fetch_enabled=True,
        ssdp_timeout_s=min(3.0, max(1.0, duration_s * 0.4)),
    )
    hosts: list[LANHost] = []

    async def _pump_bonjour() -> None:
        if bonjour is None:
            return
        try:
            async for _ in bonjour.events():
                pass
        except Exception:  # noqa: BLE001
            pass

    async def _consume() -> None:
        async for update in poller.events():
            hosts[:] = list(update.hosts)
            break

    timed_out = False
    bj_task = (
        asyncio.create_task(_pump_bonjour(), name="checkup-mdns")
        if bonjour is not None
        else None
    )
    task = asyncio.create_task(_consume(), name="checkup-lan")
    try:
        await asyncio.wait_for(task, timeout=max(3.0, duration_s))
    except asyncio.TimeoutError:
        timed_out = True
    finally:
        if bj_task is not None:
            bj_task.cancel()
        try:
            poller.stop()
        except Exception:  # noqa: BLE001
            pass
        if bonjour is not None:
            try:
                bonjour.stop()
            except Exception:  # noqa: BLE001
                pass
        if bj_task is not None:
            try:
                await asyncio.wait_for(bj_task, timeout=0.5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
    snap_fn = getattr(poller, "snapshot_hosts", None)
    if not timed_out:
        enriched = snap_fn() if callable(snap_fn) else None
        if enriched:
            hosts[:] = list(enriched)
    elif not hosts:
        partial = snap_fn() if callable(snap_fn) else None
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
    """Run one Wi-Fi scan via ``diting.app`` helper."""
    from . import _helper

    binary = _helper.find_helper()
    if binary is None:
        return [], "Wi-Fi scan unavailable: diting.app helper not found"
    try:
        results, _iface, err = _helper.scan_with_error(binary)
    except Exception as exc:  # noqa: BLE001
        return [], f"Wi-Fi scan unavailable: {exc}"
    return results, err


async def _collect_ble_devices(
    duration_s: float = 4.0,
) -> tuple[list[BLEDevice], str | None]:
    """Run one bounded BLE advertisement collection via ``diting.app``."""
    from . import _helper
    from .ble import BLEPoller

    binary = _helper.find_helper()
    if binary is None:
        return [], "BLE scan unavailable: diting.app helper not found"

    poller = BLEPoller(binary, presence_gate_s=0.0)
    latest_devices: list[BLEDevice] = []
    perm = "unknown"

    async def _consume() -> None:
        nonlocal perm
        async for update in poller.events():
            perm = update.permission_state
            latest_devices[:] = list(update.devices) + list(update.connected)

    task = asyncio.create_task(_consume(), name="checkup-ble")
    try:
        await asyncio.wait_for(task, timeout=max(1.0, min(duration_s, 5.0)))
    except asyncio.TimeoutError:
        pass
    except Exception as exc:  # noqa: BLE001
        return [], f"BLE scan unavailable: {exc}"
    finally:
        try:
            poller.stop()
        except Exception:  # noqa: BLE001
            pass

    if perm == "unknown":
        perm = getattr(poller, "permission_state", "unknown")
    if not latest_devices:
        if perm == "denied":
            return (
                [],
                "BLE scan unavailable: Bluetooth permission denied — run "
                "'diting setup' to grant Bluetooth access to diting.app",
            )
        if perm == "incompatible":
            return (
                [],
                "BLE scan unavailable: helper missing ble-scan — "
                "rebuild or reinstall diting",
            )
        if perm == "unavailable":
            return (
                [],
                "BLE scan unavailable: helper unavailable — run "
                "'diting setup' or reinstall diting",
            )
        if perm == "error":
            return (
                [],
                "BLE scan unavailable: Bluetooth powered off or helper "
                "exited with error",
            )
        if perm == "unknown":
            auth = await asyncio.to_thread(
                _helper.bluetooth_authorization_status, binary,
            )
            if auth in ("denied", "restricted", "not_determined"):
                return (
                    [],
                    f"BLE scan unavailable: Bluetooth permission {auth} — run "
                    "'diting setup' to grant Bluetooth access to diting.app",
                )
    return latest_devices, None


def _load_warm_daemon_inventory(
    *,
    expected_gateway_ip: str | None = None,
    expected_ssid: str | None = None,
    max_age_s: float = 30.0,
) -> tuple[list[LANHost], list[BLEDevice]]:
    """Read fresh (<= ``max_age_s``) warm LAN + BLE inventory from ``diting daemon``
    so one-shot checkups neither drop sleeping Wi-Fi peers nor hit 0-BLE TCC
    redaction when invoked as a non-LaunchServices subprocess."""
    try:
        from .daemon import (
            ble_device_from_inventory_dict,
            lan_host_from_inventory_dict,
            read_daemon_inventory,
        )

        inv = read_daemon_inventory(max_age_s=max_age_s)
    except Exception:  # noqa: BLE001
        return [], []
    if not isinstance(inv, dict):
        return [], []
    inv_gw = inv.get("gateway_ip")
    if (
        expected_gateway_ip
        and isinstance(inv_gw, str)
        and inv_gw
        and inv_gw != expected_gateway_ip
    ):
        return [], []
    inv_ssid = inv.get("ssid")
    if (
        expected_ssid
        and isinstance(inv_ssid, str)
        and inv_ssid
        and inv_ssid != expected_ssid
    ):
        return [], []

    warm_lan: list[LANHost] = []
    for raw_h in inv.get("lan_hosts") or ():
        if isinstance(raw_h, dict):
            h = lan_host_from_inventory_dict(raw_h)
            if h is not None:
                warm_lan.append(h)

    warm_ble: list[BLEDevice] = []
    for raw_b in inv.get("ble_devices") or ():
        if isinstance(raw_b, dict):
            b = ble_device_from_inventory_dict(raw_b)
            if b is not None:
                warm_ble.append(b)
    return warm_lan, warm_ble


def _merge_lan_hosts(
    active_hosts: list[LANHost],
    warm_hosts: list[LANHost],
) -> list[LANHost]:
    """Merge active sweep hosts with warm daemon hosts, preserving fresh IPs
    while backfilling rich daemon SSDP/Bonjour/NBNS attributes and sleeping peers."""
    from dataclasses import replace as _dc_replace

    if not warm_hosts:
        return list(active_hosts)
    if not active_hosts:
        return list(warm_hosts)

    warm_by_mac = {h.mac.lower(): h for h in warm_hosts if h.mac}
    warm_by_ip = {h.ip: h for h in warm_hosts if h.ip}
    merged: list[LANHost] = []
    seen_macs: set[str] = set()
    seen_ips: set[str] = set()

    for act in active_hosts:
        mac_l = act.mac.lower() if act.mac else ""
        w = warm_by_mac.get(mac_l) or warm_by_ip.get(act.ip)
        if w is not None:
            act = _dc_replace(
                act,
                vendor=act.vendor or w.vendor,
                vendor_raw=act.vendor_raw or w.vendor_raw,
                hostname=act.hostname or w.hostname,
                bonjour_name=act.bonjour_name or w.bonjour_name,
                bonjour_services=act.bonjour_services or w.bonjour_services,
                nbns_name=act.nbns_name or w.nbns_name,
                upnp_server=act.upnp_server or w.upnp_server,
                upnp_friendly_name=act.upnp_friendly_name or w.upnp_friendly_name,
                upnp_model=act.upnp_model or w.upnp_model,
                device_class=act.device_class or w.device_class,
                bonjour_model=act.bonjour_model or w.bonjour_model,
            )
        merged.append(act)
        if mac_l:
            seen_macs.add(mac_l)
        if act.ip:
            seen_ips.add(act.ip)

    for w in warm_hosts:
        mac_l = w.mac.lower() if w.mac else ""
        if (mac_l and mac_l in seen_macs) or (w.ip and w.ip in seen_ips):
            continue
        merged.append(w)
        if mac_l:
            seen_macs.add(mac_l)
        if w.ip:
            seen_ips.add(w.ip)
    return merged


def _merge_ble_devices(
    active_ble: list[BLEDevice],
    warm_ble: list[BLEDevice],
) -> list[BLEDevice]:
    """Merge active BLE scan results with warm daemon BLE peripherals."""
    if not warm_ble:
        return list(active_ble)
    if not active_ble:
        return list(warm_ble)
    merged: list[BLEDevice] = list(active_ble)
    seen_ids = {d.identifier.lower() for d in active_ble if d.identifier}
    for w in warm_ble:
        ident = w.identifier.lower() if w.identifier else ""
        if ident and ident in seen_ids:
            continue
        merged.append(w)
        if ident:
            seen_ids.add(ident)
    return merged


async def run_room_checkup(
    *,
    include_wifi: bool = True,
    include_ports: bool = True,
    include_ble: bool = False,
    include_gateway: bool = False,
    timeout_s: float = _DEFAULT_ONVIF_TIMEOUT_S,
    lan_duration_s: float = 20.0,
    ble_duration_s: float = 4.0,
    lan_hosts: list[LANHost] | None = None,
    wifi_aps: list[ScanResult] | None = None,
    onvif_devices: list[OnvifCamera] | None = None,
    ble_devices: list[BLEDevice] | None = None,
    port_prober=None,
    banner_prober=None,
    gateway_auditor=None,
) -> CheckupReport:
    """Execute one explicit room privacy / hidden-camera checkup.

    Optional ``lan_hosts``, ``wifi_aps``, ``onvif_devices``, ``ble_devices``,
    ``port_prober``, ``banner_prober``, and ``gateway_auditor`` arguments allow
    deterministic offline testing without touching real sockets or CoreWLAN.
    """
    errors: list[str] = []
    run_ble = include_ble or ble_devices is not None
    run_gateway = include_gateway or gateway_auditor is not None

    # Resolve gateway IP and SSID upfront when possible so gateway audit and
    # warm daemon inventory fusion validate against the active network.
    upfront_gw_ip: str | None = None
    upfront_ssid: str | None = None
    if lan_hosts is not None:
        upfront_gw_ip = next(
            (h.ip for h in lan_hosts if h.is_gateway and h.ip), None
        )
    elif run_gateway or lan_hosts is None or (run_ble and ble_devices is None):
        try:
            from .cli import _backend

            conn = _backend.get_wifi_backend()().get_connection()
            if conn is not None:
                if conn.router_ip:
                    upfront_gw_ip = conn.router_ip
                if conn.ssid:
                    upfront_ssid = conn.ssid
        except Exception:  # noqa: BLE001
            upfront_gw_ip = None

    warm_lan: list[LANHost] = []
    warm_ble: list[BLEDevice] = []
    if lan_hosts is None or (run_ble and ble_devices is None):
        warm_lan, warm_ble = _load_warm_daemon_inventory(
            expected_gateway_ip=upfront_gw_ip,
            expected_ssid=upfront_ssid,
        )

    async def _get_lan() -> tuple[list[LANHost], str | None]:
        if lan_hosts is not None:
            return list(lan_hosts), None
        active_hosts, err = await _collect_lan_hosts(lan_duration_s)
        merged = _merge_lan_hosts(active_hosts, warm_lan)
        if merged and err and "timed out" in err:
            err = None
        return merged, err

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

    async def _get_ble() -> tuple[list[BLEDevice], str | None]:
        if not run_ble:
            return [], None
        if ble_devices is not None:
            return list(ble_devices), None
        eff_ble_dur = min(ble_duration_s, 2.0) if warm_ble else ble_duration_s
        active_ble, err = await _collect_ble_devices(eff_ble_dur)
        merged = _merge_ble_devices(active_ble, warm_ble)
        if merged:
            return merged, None
        return [], err

    async def _get_gateway_upfront() -> tuple[GatewayAuditReport | None, str | None]:
        if not run_gateway or upfront_gw_ip is None:
            return None, None
        auditor = gateway_auditor or run_gateway_audit
        try:
            return await auditor(upfront_gw_ip), None
        except Exception as exc:  # noqa: BLE001
            return None, f"Gateway audit unavailable: {exc}"

    (
        (hosts, lan_err),
        onvif_list,
        (wifi_list, wifi_err),
        (ble_list, ble_err),
        (gateway_audit, gw_err),
    ) = await asyncio.gather(
        _get_lan(),
        _get_onvif(),
        _get_wifi(),
        _get_ble(),
        _get_gateway_upfront(),
    )
    if lan_err:
        errors.append(lan_err)
    if wifi_err:
        errors.append(wifi_err)
    if ble_err:
        errors.append(ble_err)
    if gw_err:
        errors.append(gw_err)
    onvif_by_ip = {c.ip: c for c in onvif_list}

    # Probe camera TCP ports only when explicitly enabled, bounded concurrency.
    open_ports_by_ip: dict[str, tuple[int, ...]] = {}
    banners_by_ip: dict[str, tuple[str | None, str | None]] = {}
    if include_ports and (hosts or onvif_list):
        sem = asyncio.Semaphore(_PORT_CONCURRENCY)
        prober = port_prober or probe_camera_ports
        # Avoid live banner sockets during unit tests that inject a custom
        # port_prober without a banner_prober.
        b_prober = (
            banner_prober
            if banner_prober is not None
            else (None if port_prober is not None else probe_host_banners)
        )

        async def _probe_host(
            ip: str,
        ) -> tuple[str, tuple[int, ...], tuple[str | None, str | None]]:
            async with sem:
                ports = tuple(await prober(ip))
                banners: tuple[str | None, str | None] = (None, None)
                if ports and b_prober is not None:
                    res = await b_prober(ip, ports)
                    if isinstance(res, tuple) and len(res) == 2:
                        banners = (res[0], res[1])
                return ip, ports, banners

        targets = list(dict.fromkeys(
            [
                h.ip
                for h in hosts
                if h.ip and not h.is_self and not h.is_gateway
            ]
            + [cam.ip for cam in onvif_list if cam.ip]
        ))
        if targets:
            probed = await asyncio.gather(
                *(_probe_host(ip) for ip in targets),
                return_exceptions=True,
            )
            for item in probed:
                if isinstance(item, tuple):
                    ip, ports, banners = item
                    if ports:
                        open_ports_by_ip[ip] = ports
                    if banners[0] or banners[1]:
                        banners_by_ip[ip] = banners

    lan_findings: list[CameraFinding] = []
    seen_ips: set[str] = set()
    for host in hosts:
        seen_ips.add(host.ip)
        rtsp_b, http_b = banners_by_ip.get(host.ip, (None, None))
        finding = assess_lan_host_camera(
            host,
            open_ports=open_ports_by_ip.get(host.ip, ()),
            onvif=onvif_by_ip.get(host.ip),
            rtsp_banner=rtsp_b,
            http_banner=http_b,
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

    lan_findings.sort(key=lambda f: (1 if f.known_device else 0, _rank_confidence(f.confidence), f.ip))
    try:
        from dataclasses import replace as _dc_replace
        from .familiarity import FamiliarityStore, default_store_path

        fam_path = default_store_path()
        if fam_path.is_file() and lan_findings:
            fam_store = FamiliarityStore(fam_path)
            enriched_lan: list[CameraFinding] = []
            for f in lan_findings:
                is_known = bool(
                    f.mac
                    and fam_store.trust_state_for(f"lan:{f.mac.strip().lower()}") == "confirmed"
                )
                enriched_lan.append(_dc_replace(f, known_device=is_known) if is_known else f)
            lan_findings = sorted(
                enriched_lan,
                key=lambda f: (1 if f.known_device else 0, _rank_confidence(f.confidence), f.ip),
            )
    except Exception:  # noqa: BLE001
        pass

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
                if rkey is not None and len(named_ssids_by_radio.get(rkey, ())) >= 1:
                    # Co-located hidden VAP on a named enterprise/mesh radio
                    # (including 1-SSID + hidden-backhaul consumer mesh) — not
                    # a standalone spy-camera AP.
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

    ble_findings: list[BleSurveillanceFinding] = []
    if run_ble:
        for dev in ble_list:
            bf = assess_ble_surveillance(dev)
            if bf is not None:
                ble_findings.append(bf)
        ble_findings.sort(
            key=lambda f: (
                _rank_confidence(f.confidence),
                -(f.rssi_dbm if f.rssi_dbm is not None else -120),
            )
        )

    if run_gateway and gateway_audit is None and gw_err is None:
        gw_ip = next((h.ip for h in hosts if h.is_gateway and h.ip), None)
        auditor = gateway_auditor or run_gateway_audit
        try:
            gateway_audit = await auditor(gw_ip)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Gateway audit unavailable: {exc}")

    gw_has_findings = (
        gateway_audit is not None and gateway_audit.verdict == "findings"
    )
    gw_ok = (
        gateway_audit is not None and gateway_audit.verdict != "unavailable"
    )
    all_failed = (
        len(hosts) == 0
        and len(onvif_list) == 0
        and (not include_wifi or len(wifi_list) == 0)
        and (not run_ble or len(ble_list) == 0)
        and (not run_gateway or not gw_ok)
        and len(errors) > 0
    )
    unreviewed_lan_findings = [f for f in lan_findings if not f.known_device]
    if unreviewed_lan_findings or wifi_findings or ble_findings or gw_has_findings:
        verdict = "findings"
    elif all_failed:
        verdict = "unavailable"
    else:
        verdict = "clear"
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
        ble_devices_scanned=len(ble_list),
        ble_findings=tuple(ble_findings),
        ble_probed=run_ble,
        gateway_audit=gateway_audit,
        gateway_probed=run_gateway,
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
        "ble_devices_scanned": report.ble_devices_scanned,
        "ports_probed": report.ports_probed,
        "wifi_probed": report.wifi_probed,
        "ble_probed": report.ble_probed,
        "gateway_probed": report.gateway_probed,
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
                "known_device": bool(f.known_device),
            }
            for f in report.lan_findings
        ],
        "known_cameras_count": sum(1 for f in report.lan_findings if f.known_device),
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
        "ble_findings": [
            {
                "identifier": f.identifier,
                "category": f.category,
                "label": f.label,
                "vendor": f.vendor,
                "rssi_dbm": f.rssi_dbm,
                "confidence": f.confidence,
                "reasons": list(f.reasons),
            }
            for f in report.ble_findings
        ],
        "gateway_audit": gateway_audit_to_dict(report.gateway_audit),
        "errors": list(report.errors),
        "limitations": list(report.limitations),
    }
