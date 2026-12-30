"""Persistent connectivity Outage Log and real-time OutageTracker.

Detects sustained link / gateway / WAN outages (default 3 consecutive lost
samples or Wi-Fi disassociation — ignoring isolated single-packet drops),
records each closed interval with start, recovery timestamp, duration, target,
cause, peak loss %, and network context to a bounded ``0600`` JSONL log
(``~/.config/diting/diting-outages.jsonl``, overridable via
``DITING_OUTAGE_LOG``).
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .paths import atomic_write_text, resolve_user_file

DEFAULT_LOSS_THRESHOLD = 3
MAX_OUTAGE_RECORDS = 500


def default_outage_log_path() -> Path:
    return resolve_user_file(
        "diting-outages.jsonl",
        env_var="DITING_OUTAGE_LOG",
        legacy_cwd_fallback=False,
    )


@dataclass(frozen=True, slots=True)
class OutageRecord:
    started_at: str
    ended_at: str
    duration_s: float
    target: str  # "wifi" | "router" | "wan"
    cause: str   # "disassociated" | "loss_burst"
    peak_loss_pct: float
    ssid: str | None = None
    gateway_ip: str | None = None
    target_ip: str | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_s": round(self.duration_s, 2),
            "target": self.target,
            "cause": self.cause,
            "peak_loss_pct": round(self.peak_loss_pct, 1),
        }
        if self.ssid:
            out["ssid"] = self.ssid
        if self.gateway_ip:
            out["gateway_ip"] = self.gateway_ip
        if self.target_ip:
            out["target_ip"] = self.target_ip
        return out

    @classmethod
    def from_json(cls, obj: dict[str, Any]) -> "OutageRecord | None":
        try:
            return cls(
                started_at=str(obj["started_at"]),
                ended_at=str(obj["ended_at"]),
                duration_s=float(obj["duration_s"]),
                target=str(obj["target"]),
                cause=str(obj["cause"]),
                peak_loss_pct=float(obj.get("peak_loss_pct", 100.0)),
                ssid=str(obj["ssid"]) if isinstance(obj.get("ssid"), str) else None,
                gateway_ip=(
                    str(obj["gateway_ip"])
                    if isinstance(obj.get("gateway_ip"), str)
                    else None
                ),
                target_ip=(
                    str(obj["target_ip"])
                    if isinstance(obj.get("target_ip"), str)
                    else None
                ),
            )
        except (KeyError, TypeError, ValueError):
            return None


class OutageStore:
    """Bounded ``0600`` JSONL store for connectivity outage intervals."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        max_records: int = MAX_OUTAGE_RECORDS,
    ) -> None:
        self._path = Path(path) if path is not None else default_outage_log_path()
        self._max_records = max(1, int(max_records))
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def append(self, record: OutageRecord) -> None:
        with self._lock:
            existing = self._read_unlocked()
            existing.append(record)
            if len(existing) > self._max_records:
                existing = existing[-self._max_records :]
            body = "".join(
                json.dumps(r.to_json(), ensure_ascii=False) + "\n"
                for r in existing
            )
            try:
                atomic_write_text(self._path, body, mode=0o600)
            except OSError:
                pass

    def _read_unlocked(self) -> list[OutageRecord]:
        if not self._path.exists():
            return []
        try:
            raw = self._path.read_text(encoding="utf-8")
        except OSError:
            return []
        records: list[OutageRecord] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                rec = OutageRecord.from_json(obj)
                if rec is not None:
                    records.append(rec)
        return records

    def read_recent(
        self,
        *,
        days: float = 7.0,
        now: datetime | None = None,
    ) -> list[OutageRecord]:
        """Return outages whose start falls within the last ``days`` days (newest first)."""
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        cutoff = ref - timedelta(days=max(0.0, float(days)))
        with self._lock:
            all_recs = self._read_unlocked()
        out: list[OutageRecord] = []
        for r in all_recs:
            try:
                started = datetime.fromisoformat(r.started_at).astimezone(timezone.utc)
            except ValueError:
                continue
            if started >= cutoff:
                out.append(r)
        out.reverse()
        return out


@dataclass
class _ActiveOutage:
    started_at: datetime
    target: str
    cause: str
    target_ip: str | None = None
    ssid: str | None = None
    gateway_ip: str | None = None
    lost_count: int = 0
    total_count: int = 0


class OutageTracker:
    """State machine detecting sustained outages from latency/link samples."""

    def __init__(
        self,
        store: OutageStore | None = None,
        *,
        loss_threshold: int = DEFAULT_LOSS_THRESHOLD,
    ) -> None:
        self._store = store
        self._loss_threshold = max(1, int(loss_threshold))
        self._consec_losses: dict[str, int] = {}
        self._first_loss_ts: dict[str, datetime] = {}
        self._active: dict[str, _ActiveOutage] = {}
        self._history: list[OutageRecord] = []

    @property
    def active_targets(self) -> tuple[str, ...]:
        return tuple(sorted(self._active.keys()))

    @property
    def session_records(self) -> list[OutageRecord]:
        return list(self._history)

    def _finish(self, key: str, ended_at: datetime) -> OutageRecord | None:
        act = self._active.pop(key, None)
        if act is None:
            return None
        end_utc = ended_at.astimezone(timezone.utc)
        start_utc = act.started_at.astimezone(timezone.utc)
        duration_s = max(0.0, (end_utc - start_utc).total_seconds())
        peak = (
            100.0
            if act.total_count <= 0
            else min(100.0, (act.lost_count / act.total_count) * 100.0)
        )
        rec = OutageRecord(
            started_at=act.started_at.astimezone().isoformat(),
            ended_at=ended_at.astimezone().isoformat(),
            duration_s=duration_s,
            target=act.target,
            cause=act.cause,
            peak_loss_pct=peak,
            ssid=act.ssid,
            gateway_ip=act.gateway_ip,
            target_ip=act.target_ip,
        )
        self._history.append(rec)
        if self._store is not None:
            self._store.append(rec)
        return rec

    def observe_sample(
        self,
        *,
        target: str,
        lost: bool,
        ts: datetime,
        target_ip: str | None = None,
        ssid: str | None = None,
        gateway_ip: str | None = None,
    ) -> OutageRecord | None:
        """Feed one latency probe sample (``router`` or ``wan``).

        Returns a closed :class:`OutageRecord` when an active outage recovers,
        otherwise ``None``.
        """
        if lost:
            streak = self._consec_losses.get(target, 0) + 1
            self._consec_losses[target] = streak
            if streak == 1:
                self._first_loss_ts[target] = ts
            if target in self._active:
                self._active[target].lost_count += 1
                self._active[target].total_count += 1
            elif streak >= self._loss_threshold:
                self._active[target] = _ActiveOutage(
                    started_at=self._first_loss_ts.get(target, ts),
                    target=target,
                    cause="loss_burst",
                    target_ip=target_ip,
                    ssid=ssid,
                    gateway_ip=gateway_ip,
                    lost_count=streak,
                    total_count=streak,
                )
            return None

        # Successful reply resets loss streak and closes any active outage.
        self._consec_losses[target] = 0
        self._first_loss_ts.pop(target, None)
        if target in self._active:
            return self._finish(target, ts)
        return None

    def observe_link_state(
        self,
        *,
        state: str,
        ts: datetime,
        ssid: str | None = None,
        gateway_ip: str | None = None,
    ) -> OutageRecord | None:
        """Feed a Wi-Fi ``associated`` / ``disassociated`` transition."""
        if state == "disassociated":
            if "wifi" not in self._active:
                self._active["wifi"] = _ActiveOutage(
                    started_at=ts,
                    target="wifi",
                    cause="disassociated",
                    ssid=ssid,
                    gateway_ip=gateway_ip,
                    lost_count=1,
                    total_count=1,
                )
            return None
        if state == "associated" and "wifi" in self._active:
            return self._finish("wifi", ts)
        return None


def summarize_outages(
    records: list[OutageRecord],
    *,
    days: float = 7.0,
) -> dict[str, Any]:
    """Compute machine-readable uptime/outage summary over ``days``."""
    window_s = max(1.0, float(days) * 86400.0)
    total_down_s = sum(max(0.0, r.duration_s) for r in records)
    uptime_pct = max(0.0, min(100.0, (1.0 - (total_down_s / window_s)) * 100.0))
    return {
        "days": days,
        "count": len(records),
        "total_downtime_s": round(total_down_s, 2),
        "uptime_pct": round(uptime_pct, 3),
        "outages": [r.to_json() for r in records],
    }
