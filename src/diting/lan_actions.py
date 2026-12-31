"""Fail-closed LAN diagnostic & control actions shared by TUI and Companion v4.

Every network action enforces strict safety boundaries:
- ``send_wol`` / ``build_wol_packet`` strictly require a 6-octet unicast MAC
  (rejecting broadcast, multicast, zero, or malformed strings fail-closed).
- ``scan_common_ports`` strictly restricts targets to private RFC1918 IPv4
  addresses inside the desktop's active ``/24`` LAN subnet (rejecting public,
  loopback, link-local, multicast, or foreign-subnet targets fail-closed).
- ``quick_ping`` invokes ``/sbin/ping`` directly via ``exec`` (never a shell)
  and validates IPv4 address syntax before spawning.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass

_MAC_SEP_RE = re.compile(r"^[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}$")
_TIME_RX = re.compile(r"time[=<]([0-9]+(?:\.[0-9]+)?)\s*ms")

# Common consumer/office LAN ports (matches mobile's port scanner scope).
COMMON_LAN_PORTS: tuple[tuple[int, str], ...] = (
    (22, "SSH"),
    (53, "DNS"),
    (80, "HTTP"),
    (443, "HTTPS"),
    (445, "SMB"),
    (548, "AFP"),
    (554, "RTSP"),
    (631, "IPP"),
    (3000, "HTTP-Alt"),
    (3389, "RDP"),
    (5000, "AirPlay/UPnP"),
    (8000, "HTTP-Alt"),
    (8080, "HTTP-Proxy"),
    (8443, "HTTPS-Alt"),
    (8554, "RTSP-Alt"),
    (9100, "Printer"),
)

_PORT_SERVICE_MAP: dict[int, str] = dict(COMMON_LAN_PORTS)


@dataclass(frozen=True, slots=True)
class PingSummary:
    ip: str
    ok: int
    total: int
    avg_ms: float | None


@dataclass(frozen=True, slots=True)
class OpenPort:
    port: int
    service: str


def parse_unicast_mac(mac: str) -> bytes:
    """Parse ``mac`` into 6 bytes if and only if it is a valid unicast MAC.

    Rejects malformed strings, all-zero ``00:00:00:00:00:00``, broadcast
    ``ff:ff:ff:ff:ff:ff``, and any multicast MAC (LSB of first octet == 1).
    """
    if not isinstance(mac, str):
        raise ValueError("MAC address must be a string")
    raw = mac.strip()
    if not _MAC_SEP_RE.match(raw):
        raise ValueError(f"invalid MAC format: {mac!r}")
    parts = re.split(r"[:-]", raw)
    octets = bytes(int(p, 16) for p in parts)
    if octets == b"\x00\x00\x00\x00\x00\x00":
        raise ValueError("zero MAC address is not valid for Wake-on-LAN")
    if octets == b"\xff\xff\xff\xff\xff\xff":
        raise ValueError("broadcast MAC address is not valid for Wake-on-LAN")
    if octets[0] & 0x01:
        raise ValueError("multicast MAC address is not valid for Wake-on-LAN")
    return octets


def build_wol_packet(mac: str) -> bytes:
    """Build the 102-byte IEEE Wake-on-LAN magic packet for a unicast MAC."""
    mac_bytes = parse_unicast_mac(mac)
    return (b"\xff" * 6) + (mac_bytes * 16)


def send_wol(
    mac: str,
    *,
    broadcast: str = "255.255.255.255",
    port: int = 9,
) -> bytes:
    """Validate ``mac`` and broadcast a Wake-on-LAN magic packet over UDP."""
    packet = build_wol_packet(mac)
    # Validate broadcast IPv4 address.
    addr = ipaddress.IPv4Address(broadcast)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (str(addr), int(port)))
    return packet


def _derive_private_networks(
    subnet_or_ip: str | None,
) -> list[ipaddress.IPv4Network]:
    """Parse one or comma-separated private LAN CIDR subnets / gateway IPs.

    - Explicit CIDR prefixes in ``/16``..``/32`` (e.g. ``10.20.0.0/22`` under
      wide-LAN mode or ``10.20.0.1/32`` for a cross-``/24`` enterprise router)
      are honoured verbatim (provided every address in the network is RFC1918
      private).
    - Bare IPv4 strings (e.g. ``192.168.1.1``) default to their enclosing
      ``/24`` subnet.
    """
    if not isinstance(subnet_or_ip, str) or not subnet_or_ip.strip():
        return []
    out: list[ipaddress.IPv4Network] = []
    for token in subnet_or_ip.split(","):
        part = token.strip()
        if not part:
            continue
        if "/" in part:
            base, prefix_raw = part.split("/", 1)
            try:
                prefix = int(prefix_raw)
            except ValueError:
                continue
            if prefix < 16 or prefix > 32:
                continue
        else:
            base = part
            prefix = 24
        try:
            ip = ipaddress.IPv4Address(base)
            net = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
        except ValueError:
            continue
        if (
            not ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or not net.network_address.is_private
            or not net.broadcast_address.is_private
        ):
            continue
        out.append(net)
    return out


def is_ip_in_active_private_lan(
    target_ip: str | None,
    active_subnet_or_gateway: str | None,
) -> bool:
    """Return True iff ``target_ip`` is an RFC1918 private host IPv4 address
    strictly inside the desktop's active LAN subnet(s) (or exact ``/32`` gateway)."""
    if not isinstance(target_ip, str) or not target_ip.strip():
        return False
    try:
        ip = ipaddress.IPv4Address(target_ip.strip())
    except ValueError:
        return False
    if (
        not ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
    ):
        return False
    nets = _derive_private_networks(active_subnet_or_gateway)
    if not nets:
        return False
    for net in nets:
        if net.prefixlen == 32:
            if ip == net.network_address:
                return True
            continue
        if ip == net.network_address or ip == net.broadcast_address:
            continue
        if ip in net:
            return True
    return False


async def _probe_tcp_port(ip: str, port: int, timeout: float) -> int | None:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port),
            timeout=timeout,
        )
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=0.1)
    except (OSError, asyncio.TimeoutError):
        pass
    del reader
    return port


async def scan_common_ports(
    ip: str,
    *,
    allowed_subnet: str | None,
    ports: tuple[int, ...] | None = None,
    timeout: float = 0.4,
    concurrency: int = 16,
) -> list[OpenPort]:
    """Scan common LAN TCP ports on ``ip``, strictly restricted to ``allowed_subnet``.

    Raises :class:`ValueError` fail-closed if ``ip`` is outside the active
    private ``/24`` LAN subnet.
    """
    if not is_ip_in_active_private_lan(ip, allowed_subnet):
        raise ValueError(
            f"port scan refused: {ip!r} is outside active private LAN {allowed_subnet!r}"
        )
    target_ports = ports if ports is not None else tuple(p for p, _ in COMMON_LAN_PORTS)
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(port: int) -> int | None:
        async with sem:
            return await _probe_tcp_port(ip.strip(), port, timeout)

    results = await asyncio.gather(*(_one(p) for p in target_ports))
    open_ports = sorted(p for p in results if p is not None)
    return [
        OpenPort(port=p, service=_PORT_SERVICE_MAP.get(p, "TCP"))
        for p in open_ports
    ]


async def quick_ping(
    ip: str,
    *,
    count: int = 3,
    timeout_ms: int = 1000,
) -> PingSummary:
    """Run ``/sbin/ping`` directly (no shell) against a validated IPv4 address."""
    clean = str(ipaddress.IPv4Address(ip.strip()))
    total = max(1, min(10, int(count)))
    wait_ms = max(200, min(5000, int(timeout_ms)))
    proc = await asyncio.create_subprocess_exec(
        "/sbin/ping",
        "-n",
        "-c",
        str(total),
        "-W",
        str(wait_ms),
        clean,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(
            proc.communicate(),
            timeout=(total * (wait_ms / 1000.0)) + 2.5,
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return PingSummary(ip=clean, ok=0, total=total, avg_ms=None)
    text = stdout.decode("utf-8", errors="replace")
    rtts = [float(m.group(1)) for m in _TIME_RX.finditer(text)]
    avg = (sum(rtts) / len(rtts)) if rtts else None
    return PingSummary(ip=clean, ok=len(rtts), total=total, avg_ms=avg)
