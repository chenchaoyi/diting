"""Shared security-hardened network & XML probing helpers.

Single source of truth for XXE/Billion-Laughs-safe XML parsing, XML
namespace stripping, and bounded TCP port reachability checks across
:mod:`diting.camera_checkup`, :mod:`diting.gateway_audit`, and
:mod:`diting.lan_probes`.
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET


def safe_parse_xml(
    raw: bytes | str,
    *,
    max_bytes: int | None = None,
) -> ET.Element | None:
    """Parse XML while rejecting DTDs and entity declarations (XXE / Billion Laughs).

    Returns ``None`` on empty input, oversized payloads, DTD/entity tokens,
    or malformed XML.
    """
    if not raw:
        return None
    raw_bytes = (
        raw
        if isinstance(raw, (bytes, bytearray))
        else raw.encode("utf-8", errors="replace")
    )
    if max_bytes is not None and len(raw_bytes) > max_bytes:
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
        return ET.fromstring(raw_bytes, parser=parser)
    except (ET.ParseError, ValueError):
        return None


def local_tag(tag: str) -> str:
    """Strip XML namespace URI from ``{ns}LocalName``."""
    return tag.rsplit("}", 1)[1] if "}" in tag else tag


async def check_tcp_port(ip: str, port: int, timeout_s: float) -> bool:
    """Return True if ``(ip, port)`` completes a TCP handshake within ``timeout_s``."""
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
