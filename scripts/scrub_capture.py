#!/usr/bin/env python3
"""Scrub a real diting JSONL capture into a committable, anonymized
fixture.

Real captures carry BSSIDs / SSIDs / IPs / MACs / device names /
hostnames / room locations — they doxx a physical location and are PII,
so the repo git-ignores `diting-*.jsonl` and never commits them. This
tool delegates field selection and nested scrubbing to
``diting.analyze.scrub_event`` (single source of truth), formatting
handles into valid fixture shapes (locally-administered MACs
``02:00:00:...``, private IPs ``10.0.x.y`` / ``fe80::n``, ``SSID-n``,
etc.) so the scrubbed file remains parseable as a realistic `analyze`
fixture.

Deterministic: same input → same output, first-seen handle order.

    python scripts/scrub_capture.py diting-YYYYMMDD-HHMMSS.jsonl > out.jsonl
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running directly as `python scripts/scrub_capture.py` from repo root.
_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from diting.analyze import _SCRUB_FIELDS, Anonymizer, scrub_event  # noqa: E402

# Re-export canonical field table for tests/introspection.
SCRUB_FIELDS = _SCRUB_FIELDS


class _FixtureAnonymizer(Anonymizer):
    """Anonymizer emitting fixture-shaped handles (valid MAC / IP syntax)."""

    _FMT = {
        "ssid": "SSID-{n}",
        "host": "host-{n}",
        "name": "dev-{n}",
        "ble": "id-{n}",
        "location": "loc-{n}",
    }

    def _format_handle(self, kind: str, index: int, original: str) -> str:
        if kind in ("mac", "bssid"):
            return (
                f"02:00:00:{(index >> 16) & 0xFF:02x}:"
                f"{(index >> 8) & 0xFF:02x}:{index & 0xFF:02x}"
            )
        if kind == "ip":
            if original and ":" in original:
                return f"fe80::{index:x}"
            return f"10.0.{(index >> 8) & 0xFF}.{index & 0xFF}"
        fmt = self._FMT.get(kind)
        if fmt is not None:
            return fmt.format(n=index)
        return super()._format_handle(kind, index, original)


def scrub_row(row: dict, handles: _FixtureAnonymizer) -> dict:
    return scrub_event(row, handles)


def scrub_lines(lines) -> list[str]:
    handles = _FixtureAnonymizer()
    out: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue  # drop garbage, same as the analyser
        out.append(json.dumps(scrub_row(row, handles), ensure_ascii=False))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        for line in scrub_lines(fh):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
