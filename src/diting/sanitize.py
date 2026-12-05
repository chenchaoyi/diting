"""Text sanitization and bounded-queue helpers for untrusted network input.

Wireless / LAN broadcasts (SSIDs, BLE local names, Bonjour service names,
NBNS / UPnP strings) are attacker-controlled strings rendered in terminals and
written to JSONL logs. Stripping ANSI escape sequences and C0/C1 control
characters at ingestion prevents terminal escape injection while preserving
printable ASCII and UTF-8/CJK text verbatim.
"""

from __future__ import annotations

import asyncio
import re
from typing import TypeVar

# ANSI CSI (\x1b[...cmd), OSC (\x1b]...\x07 or ST), and 2-byte ESC sequences.
_ANSI_ESC_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
# C0 control chars (\x00-\x1f), DEL (\x7f), and C1 control chars (\x80-\x9f).
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

_T = TypeVar("_T")


def sanitize_text(value: str | None) -> str | None:
    """Strip ANSI escape sequences and control characters from ``value``.

    Returns ``None`` when input is ``None``; preserves printable Unicode
    (including CJK) unchanged.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    cleaned = _ANSI_ESC_RE.sub("", value)
    cleaned = _CTRL_RE.sub("", cleaned)
    return cleaned


def put_bounded(queue: "asyncio.Queue[_T]", item: _T) -> None:
    """Enqueue ``item`` onto a bounded queue, dropping the oldest entry if full.

    Prevents slow/paused consumers from either stalling producer tasks or
    growing memory unboundedly during 24x7 operation.
    """
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(item)
    except asyncio.QueueFull:
        pass
