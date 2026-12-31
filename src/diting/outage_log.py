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
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .paths import atomic_write_text, resolve_user_file

DEFAULT_LOSS_THRESHOLD = 3
MAX_OUTAGE_RECORDS = 500
WAN_HEALTHY_WINDOW_S = 8.0
SUSPEND_WALL_DRIFT_S = 5.0
SUSPEND_SAMPLE_GAP_S = 20.0
POST_WAKE_GRACE_S = 12.0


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
        """Return outages overlapping the last ``days`` days (newest first)."""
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
            try:
                ended = datetime.fromisoformat(r.ended_at).astimezone(timezone.utc)
            except ValueError:
                ended = started
            if max(started, ended) >= cutoff:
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
    last_loss_ts: datetime | None = None
    last_loss_mono: float | None = None
    had_overlapping_wan_outage: bool = False


UNPROBED_GAP_MAX_S = 15.0


class OutageTracker:
    """State machine detecting sustained outages from latency/link samples."""

    def __init__(
        self,
        store: OutageStore | None = None,
        *,
        loss_threshold: int = DEFAULT_LOSS_THRESHOLD,
        monotonic: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._loss_threshold = max(1, int(loss_threshold))
        self._monotonic = monotonic
        self._wall_clock = wall_clock
        self._consec_losses: dict[str, int] = {}
        self._first_loss_ts: dict[str, datetime] = {}
        self._active: dict[str, _ActiveOutage] = {}
        self._history: list[OutageRecord] = []
        self._cached_recent_count: int = 0
        self._cached_recent_mono: float = 0.0
        self._last_wall_s: float | None = None
        self._last_mono_s: float | None = None
        self._wake_grace_until_mono: float = 0.0
        self._last_wan_ok_mono: float | None = None
        self._last_wan_ok_ts: datetime | None = None

    @property
    def active_targets(self) -> tuple[str, ...]:
        return tuple(sorted(self._active.keys()))

    @property
    def session_records(self) -> list[OutageRecord]:
        return list(self._history)

    def _reset_inflight_for_suspend(self, now_mono: float) -> None:
        self._active.clear()
        self._consec_losses.clear()
        self._first_loss_ts.clear()
        self._last_wan_ok_mono = None
        self._last_wan_ok_ts = None
        self._wake_grace_until_mono = now_mono + POST_WAKE_GRACE_S

    def _check_suspend_and_update_clocks(self) -> tuple[float, bool]:
        """Advance tracked clocks; if Mac lid-close sleep or process suspend
        occurred, clear in-flight streaks and arm a 12s post-wake grace window."""
        now_mono = float(self._monotonic())
        now_wall = float(self._wall_clock())
        if self._last_mono_s is not None and self._last_wall_s is not None:
            dt_mono = now_mono - self._last_mono_s
            dt_wall = now_wall - self._last_wall_s
            if (
                (dt_wall - dt_mono) > SUSPEND_WALL_DRIFT_S
                or dt_mono > SUSPEND_SAMPLE_GAP_S
            ):
                self._reset_inflight_for_suspend(now_mono)
                self._last_mono_s = now_mono
                self._last_wall_s = now_wall
                return now_mono, True
        self._last_mono_s = now_mono
        self._last_wall_s = now_wall
        return now_mono, (now_mono < self._wake_grace_until_mono)

    def is_in_wake_grace(self) -> bool:
        return float(self._monotonic()) < self._wake_grace_until_mono

    def is_wan_healthy(
        self,
        *,
        now_mono: float | None = None,
        ts: datetime | None = None,
    ) -> bool:
        """Return True when WAN transit succeeded within ~8s and WAN is not in outage."""
        if self._last_wan_ok_mono is None:
            return False
        if (
            self._consec_losses.get("wan", 0) >= self._loss_threshold
            or "wan" in self._active
        ):
            return False
        cur_mono = float(self._monotonic()) if now_mono is None else now_mono
        if (cur_mono - self._last_wan_ok_mono) > WAN_HEALTHY_WINDOW_S:
            return False
        if ts is not None and self._last_wan_ok_ts is not None:
            dt_ts = (
                ts.astimezone(timezone.utc)
                - self._last_wan_ok_ts.astimezone(timezone.utc)
            ).total_seconds()
            if dt_ts > WAN_HEALTHY_WINDOW_S or dt_ts < -WAN_HEALTHY_WINDOW_S:
                return False
        return True

    def should_suppress_router_loss(self, *, ts: datetime | None = None) -> bool:
        """True when router ICMP loss should be suppressed due to post-wake
        grace or healthy upstream WAN transit (router CoPP rate limiting)."""
        return self.is_in_wake_grace() or self.is_wan_healthy(ts=ts)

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
        if len(self._history) > MAX_OUTAGE_RECORDS:
            del self._history[:-MAX_OUTAGE_RECORDS]
        self._cached_recent_mono = 0.0
        if self._store is not None:
            self._store.append(rec)
        return rec

    def recent_count(self, *, days: float = 7.0) -> int:
        """Return recent outage count backed by persistent :class:`OutageStore`
        (cached for 15s so 5s daemon status snapshots stay lightweight)."""
        if self._store is None:
            return len(self._history)
        now_mono = float(self._monotonic())
        if (
            self._cached_recent_mono > 0.0
            and (now_mono - self._cached_recent_mono) < 15.0
        ):
            return self._cached_recent_count
        count = len(self._store.read_recent(days=days))
        self._cached_recent_count = count
        self._cached_recent_mono = now_mono
        return count

    def observe_network_change(
        self,
        *,
        ts: datetime | None = None,
        ssid: str | None = None,
        gateway_ip: str | None = None,
    ) -> None:
        """Discard in-flight router/WAN loss streaks from a previous network.

        Prevents an unrouted commute or network transition from closing a
        prior gateway's open loss streak against a newly joined router's ping.
        """
        _ = (ts, ssid, gateway_ip)
        for sub in ("router", "wan"):
            self._active.pop(sub, None)
            self._consec_losses.pop(sub, None)
            self._first_loss_ts.pop(sub, None)
        self._last_wan_ok_mono = None
        self._last_wan_ok_ts = None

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
        now_mono, in_grace = self._check_suspend_and_update_clocks()
        existing = self._active.get(target)
        if existing is not None:
            # Fence across network/gateway switches so Network B never closes
            # an open streak from Network A.
            if (
                gateway_ip
                and existing.gateway_ip
                and existing.gateway_ip != gateway_ip
            ):
                self._active.pop(target, None)
                self._consec_losses.pop(target, None)
                self._first_loss_ts.pop(target, None)
                existing = None
            elif (
                existing.last_loss_mono is not None
                and (now_mono - existing.last_loss_mono) > UNPROBED_GAP_MAX_S
            ):
                # An unprobed DarkWake / unrouted gap (>15s between 1 Hz ticks)
                # must not stretch `ended_at - started_at` across unprobed time.
                clamp_end = existing.last_loss_ts or existing.started_at
                closed_prev = None
                if (
                    clamp_end.astimezone(timezone.utc)
                    - existing.started_at.astimezone(timezone.utc)
                ).total_seconds() >= max(1.0, float(self._loss_threshold - 1)):
                    closed_prev = self._finish(target, clamp_end)
                else:
                    self._active.pop(target, None)
                self._consec_losses.pop(target, None)
                self._first_loss_ts.pop(target, None)
                if not lost:
                    if target == "wan":
                        self._last_wan_ok_mono = now_mono
                        self._last_wan_ok_ts = ts
                    return closed_prev
                existing = None

        wan_in_loss = (
            "wan" in self._active
            or self._consec_losses.get("wan", 0) >= self._loss_threshold
        )
        if lost:
            if in_grace:
                return None
            if target == "wan" and "router" in self._active:
                self._active["router"].had_overlapping_wan_outage = True
            if target == "router" and self.is_wan_healthy(now_mono=now_mono, ts=ts):
                # Enterprise/home router ICMP CoPP: WAN packets are transiting
                # through the gateway cleanly, so control-plane ICMP drops are
                # not a forwarding outage. Keep at most pre-threshold streak in
                # case WAN itself fails on the next sample tick.
                prev = self._consec_losses.get("router", 0)
                if prev == 0:
                    self._first_loss_ts["router"] = ts
                self._consec_losses["router"] = min(
                    max(0, self._loss_threshold - 1),
                    prev + 1,
                )
                return None
            streak = self._consec_losses.get(target, 0) + 1
            self._consec_losses[target] = streak
            if streak == 1:
                self._first_loss_ts[target] = ts
            if target in self._active:
                act = self._active[target]
                act.lost_count += 1
                act.total_count += 1
                act.last_loss_ts = ts
                act.last_loss_mono = now_mono
                if target == "router" and wan_in_loss:
                    act.had_overlapping_wan_outage = True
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
                    last_loss_ts=ts,
                    last_loss_mono=now_mono,
                    had_overlapping_wan_outage=(target == "router" and wan_in_loss),
                )
            return None

        # Successful reply resets loss streak and closes any active outage.
        wan_was_in_outage = target == "wan" and wan_in_loss
        if wan_was_in_outage and "router" in self._active:
            self._active["router"].had_overlapping_wan_outage = True
        self._consec_losses[target] = 0
        self._first_loss_ts.pop(target, None)
        if target == "wan":
            self._last_wan_ok_mono = now_mono
            self._last_wan_ok_ts = ts
            # A live WAN reply while WAN itself was continuously healthy proves
            # gateway forwarding is up (CoPP-only router ICMP drop). If router
            # co-failed alongside a genuine WAN outage, close router cleanly at
            # `ts` instead of erasing the co-outage on the subsequent WAN tick.
            if not wan_was_in_outage:
                if "router" in self._active and self._active["router"].cause == "loss_burst":
                    if self._active["router"].had_overlapping_wan_outage:
                        self._finish("router", ts)
                    else:
                        self._active.pop("router", None)
                self._consec_losses.pop("router", None)
                self._first_loss_ts.pop("router", None)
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
        _now_mono, in_grace = self._check_suspend_and_update_clocks()
        if state == "disassociated":
            # Clear in-flight router/wan loss streaks so a multi-hour Wi-Fi
            # disconnect or sleep is recorded once as a `wifi` disassociation
            # rather than triple-counted across router + wan on reconnect.
            for sub in ("router", "wan"):
                self._active.pop(sub, None)
                self._consec_losses.pop(sub, None)
                self._first_loss_ts.pop(sub, None)
            self._last_wan_ok_mono = None
            self._last_wan_ok_ts = None
            if in_grace:
                return None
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
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute machine-readable uptime/outage summary over ``days``.

    Total downtime merges overlapping ``[started_at, ended_at]`` intervals
    (clamped to the ``days`` window when ``now`` or record timestamps resolve)
    so simultaneous ``wifi`` + ``router`` + ``wan`` failures never double- or
    triple-count elapsed wall-clock downtime.
    """
    window_s = max(1.0, float(days) * 86400.0)
    ref_utc = (now.astimezone(timezone.utc) if now is not None else None)
    cutoff_utc = (
        ref_utc - timedelta(seconds=window_s)
        if ref_utc is not None
        else None
    )
    intervals: list[tuple[float, float]] = []
    fallback_down_s = 0.0
    for r in records:
        try:
            s_dt = datetime.fromisoformat(r.started_at).astimezone(timezone.utc)
            e_dt = datetime.fromisoformat(r.ended_at).astimezone(timezone.utc)
            if cutoff_utc is not None and s_dt < cutoff_utc:
                s_dt = cutoff_utc
            if ref_utc is not None and e_dt > ref_utc:
                e_dt = ref_utc
            s_epoch = s_dt.timestamp()
            e_epoch = e_dt.timestamp()
            if e_epoch > s_epoch:
                intervals.append((s_epoch, e_epoch))
        except (ValueError, OSError, OverflowError):
            fallback_down_s += max(0.0, r.duration_s)

    merged_s = 0.0
    if intervals:
        intervals.sort(key=lambda pair: pair[0])
        cur_s, cur_e = intervals[0]
        for nxt_s, nxt_e in intervals[1:]:
            if nxt_s <= cur_e:
                if nxt_e > cur_e:
                    cur_e = nxt_e
            else:
                merged_s += cur_e - cur_s
                cur_s, cur_e = nxt_s, nxt_e
        merged_s += cur_e - cur_s

    total_down_s = min(window_s, merged_s + fallback_down_s)
    uptime_pct = max(0.0, min(100.0, (1.0 - (total_down_s / window_s)) * 100.0))
    return {
        "days": days,
        "count": len(records),
        "total_downtime_s": round(total_down_s, 2),
        "uptime_pct": round(uptime_pct, 3),
        "outages": [r.to_json() for r in records],
    }
