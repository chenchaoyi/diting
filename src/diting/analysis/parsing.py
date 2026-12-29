"""JSONL reading, forgiving ISO-8601 timestamp parsing, sorting, and filtering."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# ---------- parsing ----------

def parse_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL log file. Malformed lines (truncated last
    line from a hard kill, anything that isn't a JSON object)
    are silently skipped — a real-world log is allowed to have
    a partial trailing line and the analyser must not crash."""
    out: list[dict[str, Any]] = []
    if not path.is_file():
        return out
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                out.append(obj)
    except OSError:
        return out
    return out


def _parse_ts(s: str) -> datetime | None:
    """Forgiving ISO-8601 parser. Returns None on garbage so the
    analyser's downstream sorting / windowing skips a bad row
    rather than blowing up the whole report. Naive timestamps (missing
    a timezone offset) are normalized to UTC so mixed naive+aware logs
    never raise ``TypeError`` on subtraction or comparison."""
    if not isinstance(s, str) or not s:
        return None
    try:
        # Python 3.11+ handles trailing 'Z' natively in fromisoformat.
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _ble_stable_key(row: dict[str, Any]) -> str | None:
    """Stable physical-device identity for a BLE JSONL row.

    Prefers the local salted HMAC ``stable_id`` stamped at capture time
    (preserving full manufacturer-payload / service-data-id fidelity
    without persisting raw payloads); falls back to reconstructing the
    familiarity ladder for older logs without ``stable_id``.
    """
    sid = row.get("stable_id")
    if isinstance(sid, str) and sid:
        return sid
    from ..familiarity import familiarity_key
    return familiarity_key(
        "ble",
        manufacturer_hex=row.get("manufacturer_hex"),
        vendor_id=row.get("vendor_id"),
        name=row.get("name"),
        service_data_id=row.get("service_data_id"),
        vendor=row.get("vendor"),
    )


def sort_events_by_epoch(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return ``events`` sorted chronologically by parsed UTC epoch rather
    than lexicographical ISO string order (which misorders mixed offsets
    like ``+08:00`` vs ``+00:00``)."""
    def _key(ev: dict[str, Any]) -> tuple[int, float]:
        ts = _parse_ts(ev.get("ts", ""))
        if ts is None:
            return (1, 0.0)
        return (0, ts.timestamp())

    return sorted(events, key=_key)


# ---------- since-filter parsing ----------

_SINCE_RE = re.compile(r"^(\d+)([smhd])$")


def parse_since(value: str) -> timedelta:
    """Parse `<int><unit>` (`30d` / `24h` / `90m` / `60s`) → timedelta.

    Raises ValueError with a clear message when the input doesn't
    match the supported shape.
    """
    m = _SINCE_RE.match(value.strip())
    if not m:
        raise ValueError(
            f"unparseable duration {value!r}; expected forms like "
            "30d / 7d / 24h / 90m / 60s"
        )
    n = int(m.group(1))
    unit = m.group(2)
    return timedelta(seconds=n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit])


def filter_since(
    events: list[dict[str, Any]],
    since: timedelta,
    *,
    now: datetime | None = None,
    preserve_session_meta: bool = False,
) -> list[dict[str, Any]]:
    """Return only events whose timestamp is within `since` of `now`.

    Naive in design: walks the list once. The CLI already sorts by
    timestamp before calling us so the filtered output stays in
    order. `now` is exposed for tests; production callers omit it.

    When ``preserve_session_meta=True`` and at least one event survives
    the cutoff but no ``session_meta`` event falls inside the window,
    the most recent pre-cutoff ``session_meta`` is carried forward
    without a ``ts`` field so scene, monitoring coverage, and LLM
    priors remain intact without stretching ``span_start``.
    """
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    cutoff = ref - since
    out: list[dict[str, Any]] = []
    last_pre_meta: dict[str, Any] | None = None
    has_in_window_meta = False
    for ev in events:
        ts = _parse_ts(ev.get("ts", ""))
        if ts is None or ts >= cutoff:
            out.append(ev)
            if ev.get("type") == "session_meta":
                has_in_window_meta = True
        elif preserve_session_meta and ev.get("type") == "session_meta":
            last_pre_meta = ev
    if preserve_session_meta and out and not has_in_window_meta and last_pre_meta is not None:
        carried = {k: v for k, v in last_pre_meta.items() if k != "ts"}
        out.insert(0, carried)
    return out

