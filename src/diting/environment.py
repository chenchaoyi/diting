"""Rolling RSSI variance → RF-stir event detector.

The Environment line in the Diagnostics panel and the modal Events
browser both read from this module. We compute, per BSSID, a rolling
short-window standard deviation of RSSI and compare it to a long-
window adaptive median; a spike fires an :class:`RFStirEvent`.

This is a *correlation* signal, never causation: the user's body
walking through a Fresnel zone moves RSSI, but so does a neighbour's
AP rebooting and so does the OS refreshing its background-scan
cadence. The wording on every surface is "something changed", never
"a person is here".

Per-AP fusion modes
-------------------

Auto-classified by the AP's typical RSSI:

- ``co_located`` (rssi >= -65 dBm): redundancy fusion. A spike must
  occur on >= 2 co-located APs at roughly the same time to count as
  a *high-confidence* event. Single-AP spikes still surface but with
  ``confidence == "medium"``.
- ``spatial_channel`` (rssi -65..-85 dBm): each AP is its own event
  lane, labelled with the AP's inventory name from ``aps.yaml`` so
  a stir on ``2F-书房`` reads as "2F-书房" rather than being merged
  into a generic "something nearby".
- ``ignored`` (rssi < -85 dBm): too noisy to trust; dropped.

Calibration
-----------

When ``./diting-baseline.json`` exists (written by ``diting
calibrate``) it overrides the adaptive median with a fixed
"the-room-is-empty" σ baseline, which makes the ``stable`` /
``active`` / ``quiet`` qualifier on the diagnostic line meaningful.
Without the file the adaptive baseline approach still works — it
just drifts overnight and may fire false positives the next morning
(documented limitation).
"""

from __future__ import annotations

import json
import math
import statistics
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .network import NetworkInventory, cluster_label
from .paths import atomic_write_text


def _aware(dt: datetime) -> datetime:
    """Normalize to offset-aware, treating naive as LOCAL time (the
    ``event_log._iso`` convention). The monitor ingests timestamps from
    several producers and compares them against caller-supplied nows;
    mixing naive and aware in those comparisons raises ``TypeError``,
    so every entry point normalizes at the boundary."""
    return dt.astimezone() if dt.tzinfo is None else dt


# Spec-defined defaults; surfaced as constants so the events pipeline
# (and the modal stats panel) can reference them directly.
DEFAULT_BASELINE_WINDOW_S = 300.0      # 5 minutes
DEFAULT_SPIKE_WINDOW_S = 5.0           # 5 seconds
DEFAULT_SPIKE_RATIO = 2.5              # current σ > 2.5× baseline
DEFAULT_SPIKE_MIN_DB = 3.0             # AND current σ > 3 dB absolute
DEFAULT_COOLDOWN_S = 8.0               # min seconds between events from one AP

# RSSI thresholds that classify an AP into one of the three fusion
# modes. The dBm values come straight from the spec.
CO_LOCATED_RSSI = -65
IGNORE_BELOW_RSSI = -85

# RF-stir-specific guard against a stale event firing forever after
# a single big spike: the σ has to drop back below the absolute floor
# before the same AP can fire again.
DEFAULT_REARM_DB = 1.5
# Re-arming additionally requires the below-floor condition to PERSIST for
# this long. A neighbour AP sampled only at scan cadence (~7 s) frequently
# has too few samples in the 5 s spike window for σ to be computable; that
# "no data" state must not be read as "stir ended". Requiring a sustained,
# *computable* quiet period before re-arming collapses one ongoing episode to
# a single event instead of re-firing every tick.
DEFAULT_REARM_DEBOUNCE_S = 30.0


@dataclass(frozen=True, slots=True)
class RFStirEvent:
    """One rolling-σ threshold crossing.

    `ssid` is the SSID associated with the BSSID at the moment the
    threshold crossed. Default-None for backwards compat with code
    paths that construct the event without going through the
    environment monitor; the monitor always fills it from the
    current `Connection` when it has one.
    """
    timestamp: datetime
    bssid: str
    location: str         # AP name (inventory) or cluster_label
    magnitude_db: float   # the σ that triggered the event
    duration_s: float     # how long σ has been above threshold
    confidence: str       # 'low' | 'medium' | 'high'
    mode: str             # 'co_located' | 'spatial_channel'
    ssid: str | None = None


@dataclass(frozen=True, slots=True)
class APBaseline:
    """One AP's rolling baseline, exposed for the modal stats panel."""
    bssid: str
    location: str
    mode: str             # 'co_located' | 'spatial_channel' | 'ignored'
    samples: int
    baseline_sigma: float | None
    current_sigma: float | None
    last_rssi: int | None


class EnvironmentMonitor:
    """Rolling-σ tracker + event firer.

    See :func:`ingest` for the call cadence (every connection update
    + every neighbour BSSID seen in scan results) and
    :func:`fire_events` for the integration with the events ring
    buffer.
    """

    def __init__(
        self,
        *,
        inventory: NetworkInventory,
        baseline_window_s: float = DEFAULT_BASELINE_WINDOW_S,
        spike_window_s: float = DEFAULT_SPIKE_WINDOW_S,
        spike_ratio: float = DEFAULT_SPIKE_RATIO,
        spike_min_db: float = DEFAULT_SPIKE_MIN_DB,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        rearm_db: float = DEFAULT_REARM_DB,
        rearm_debounce_s: float = DEFAULT_REARM_DEBOUNCE_S,
        calibration: dict | None = None,
        max_bssids: int = 2048,
    ) -> None:
        self._inventory = inventory
        self._baseline_window = timedelta(seconds=baseline_window_s)
        self._spike_window = timedelta(seconds=spike_window_s)
        self._spike_ratio = spike_ratio
        self._spike_min_db = spike_min_db
        self._cooldown = timedelta(seconds=cooldown_s)
        self._rearm_db = rearm_db
        self._rearm_debounce = timedelta(seconds=rearm_debounce_s)
        self._max_bssids = max(1, max_bssids)
        # Per-AP state, keyed by BSSID lower-case. Bounded to `_max_bssids`
        # so 24x7 operation in dense RF evicts the stalest BSSID first.
        self._state: dict[str, dict] = {}
        # Median of all observed RSSIs for each AP, updated on every
        # ingest. Used to bucket each AP into co_located / spatial /
        # ignored at fire-time.
        self._median_rssi: dict[str, int] = {}
        self._calibration = calibration or {}

    def ingest(
        self,
        bssid: str,
        rssi_dbm: int | None,
        now: datetime,
        ssid: str | None = None,
    ) -> None:
        """Record one (timestamp, rssi) sample for ``bssid``.

        Called at WiFi-poll cadence for the currently-associated BSSID
        (1 Hz) and at scan cadence for every neighbour BSSID seen in
        the scan list (~7 s). Samples with ``rssi_dbm is None`` are
        silently dropped — we cannot reason about variance from
        missing data.

        ``ssid`` is the network name broadcast by ``bssid`` at this
        sample's moment. Optional + default-None for backward compat
        with callers that don't have an SSID handy (TCC-redacted
        path). The latest non-None value SHALL be remembered so the
        fired ``RFStirEvent`` can carry the SSID even when the most
        recent ingest dropped through with None.
        """
        if rssi_dbm is None or not bssid:
            return
        now = _aware(now)
        b = bssid.lower()
        if b not in self._state and len(self._state) >= self._max_bssids:
            stalest = min(
                self._state.items(),
                key=lambda kv: kv[1].get("last_seen") or now,
            )[0]
            self._state.pop(stalest, None)
            self._median_rssi.pop(stalest, None)
        state = self._state.setdefault(b, {
            "bssid": b,
            "history": deque(),
            "last_event_at": None,
            "last_above_threshold_at": None,
            "last_rssi": None,
            "last_seen": now,
            "armed": True,
            "rearm_below_since": None,
            "ssid": None,
        })
        state["history"].append((now, rssi_dbm))
        state["last_rssi"] = rssi_dbm
        state["last_seen"] = now
        if ssid is not None and ssid != "":
            state["ssid"] = ssid
        # Trim out anything older than the baseline window.
        cutoff = now - self._baseline_window
        history = state["history"]
        while history and history[0][0] < cutoff:
            history.popleft()
        # Track running median across this AP's recent history so
        # mode classification doesn't oscillate on a single bad sample.
        if history:
            self._median_rssi[b] = int(
                statistics.median(rssi for _, rssi in history)
            )

    def _radio_key(self, bssid: str) -> str:
        """Group virtual SSIDs sharing the same physical radio.

        Uses the resolved inventory AP name when configured; otherwise strips
        the last hex nibble (`/44` BSSID prefix, e.g. `1c:28:af:5e:b3:6`) so
        multi-BSSID enterprise APs count as one physical radio.
        """
        resolved = self._inventory.resolve(bssid)
        if resolved:
            return f"ap:{resolved}"
        b = bssid.lower()
        if len(b) == 17 and b.count(":") == 5:
            return b[:16]
        return b

    def fire_events(self, now: datetime) -> list[RFStirEvent]:
        """Scan all APs and return any events the latest sample fired.

        Deduplicates multiple virtual BSSIDs belonging to the same physical
        radio so one enterprise AP broadcasting 4+ SSIDs emits at most one
        event per episode and counts as ONE physical AP in co-located
        redundancy fusion.
        """
        now = _aware(now)
        candidates: list[tuple[str, str, float, str]] = []
        # (bssid, location, magnitude_db, mode)
        for bssid, state in self._state.items():
            mode = self._classify_mode(bssid)
            if mode == "ignored":
                continue
            if not state["armed"]:
                current = self._current_sigma(state, now)
                if current is not None and current < self._rearm_db:
                    since = state["rearm_below_since"]
                    if since is None:
                        state["rearm_below_since"] = now
                    elif (now - since) >= self._rearm_debounce:
                        state["armed"] = True
                        state["rearm_below_since"] = None
                else:
                    state["rearm_below_since"] = None
                continue
            current = self._current_sigma(state, now)
            baseline = self._baseline_sigma(bssid, state, now)
            if current is None:
                continue
            if current < self._spike_min_db:
                continue
            if baseline is not None and current < baseline * self._spike_ratio:
                continue
            last = state["last_event_at"]
            if last is not None and (now - last) < self._cooldown:
                continue
            location = self._location(bssid)
            candidates.append((bssid, location, float(current), mode))

        if not candidates:
            return []

        # Collapse multiple virtual BSSIDs on the same physical radio to one
        # representative (highest magnitude, preferring a named SSID) and suppress
        # radios that already fired within cooldown.
        recently_fired_radios: set[str] = {
            self._radio_key(b)
            for b, st in self._state.items()
            if st["last_event_at"] is not None
            and (now - st["last_event_at"]) < self._cooldown
        }
        by_radio: dict[str, list[tuple[str, str, float, str]]] = {}
        for cand in candidates:
            rkey = self._radio_key(cand[0])
            if rkey in recently_fired_radios:
                continue
            by_radio.setdefault(rkey, []).append(cand)
        if not by_radio:
            return []

        deduped_candidates: list[tuple[str, str, float, str]] = []
        for group in by_radio.values():
            best = max(
                group,
                key=lambda c: (
                    c[2],
                    1 if self._state[c[0]].get("ssid") else 0,
                    c[0],
                ),
            )
            deduped_candidates.append(best)

        # Co-located redundancy fusion counted by DISTINCT PHYSICAL RADIOS
        # (not virtual SSIDs on the same physical AP).
        same_tick_co_radios = {
            self._radio_key(c[0]) for c in deduped_candidates if c[3] == "co_located"
        }
        recent_co_radios = {
            self._radio_key(b)
            for b, st in self._state.items()
            if self._classify_mode(b) == "co_located"
            and st["last_event_at"] is not None
            and (now - st["last_event_at"]) <= self._spike_window
        }
        co_count = len(same_tick_co_radios | recent_co_radios)
        events: list[RFStirEvent] = []
        fired_radios: set[str] = set()
        for bssid, location, magnitude, mode in deduped_candidates:
            state = self._state[bssid]
            if mode == "co_located":
                confidence = "high" if co_count >= 2 else "medium"
            else:
                confidence = "medium"
            duration_s = self._duration_above_threshold(state, now)
            events.append(RFStirEvent(
                timestamp=now,
                bssid=bssid,
                location=location,
                magnitude_db=round(magnitude, 1),
                duration_s=round(duration_s, 1),
                confidence=confidence,
                mode=mode,
                ssid=state.get("ssid"),
            ))
            fired_radios.add(self._radio_key(bssid))
        # Disarm every virtual BSSID sharing a fired physical radio so sibling
        # SSIDs on the same AP do not re-fire the same episode seconds later.
        for b, st in self._state.items():
            if self._radio_key(b) in fired_radios:
                st["last_event_at"] = now
                st["armed"] = False
                st["rearm_below_since"] = None
        return events

    def baseline_summary(self) -> list[APBaseline]:
        """Per-AP statistics for the modal Events screen.

        Sorted by mode (co_located first, then spatial_channel, then
        ignored) and within each mode by descending sample count, so
        the modal's bottom panel reads in priority order without the
        renderer having to think about it.
        """
        out: list[APBaseline] = []
        order = {"co_located": 0, "spatial_channel": 1, "ignored": 2}
        # Snapshot now so the comparison is stable across the loop.
        now = datetime.now().astimezone()
        for bssid, state in self._state.items():
            mode = self._classify_mode(bssid)
            baseline = self._baseline_sigma(bssid, state, now)
            current = self._current_sigma(state, now)
            out.append(APBaseline(
                bssid=bssid,
                location=self._location(bssid),
                mode=mode,
                samples=len(state["history"]),
                baseline_sigma=(
                    None if baseline is None else round(baseline, 1)
                ),
                current_sigma=(
                    None if current is None else round(current, 1)
                ),
                last_rssi=state["last_rssi"],
            ))
        out.sort(key=lambda b: (order.get(b.mode, 9), -b.samples))
        return out

    def get_rssi_history(self, bssid: str) -> list[tuple[datetime, int]]:
        """Per-BSSID RSSI history as (timestamp, dBm) pairs.

        Exposed for the Wi-Fi detail modal's Signal-history sparkline.
        Returns the live deque snapshot (oldest → newest); callers
        SHOULD treat the list as read-only — mutating it would corrupt
        the monitor's rolling window. Returns an empty list when the
        BSSID is unknown to the monitor.
        """
        if not bssid:
            return []
        state = self._state.get(bssid.lower())
        if state is None:
            return []
        return list(state["history"])

    def get_baseline(self, bssid: str) -> APBaseline | None:
        """Single-AP baseline for the Wi-Fi detail modal.

        Same fields `baseline_summary()` would render for this BSSID,
        but without scanning every tracked AP. Returns `None` when
        the BSSID is unknown to the monitor or has zero samples (a
        renderer using this for the σ label can then omit the row).
        """
        if not bssid:
            return None
        b = bssid.lower()
        state = self._state.get(b)
        if state is None or not state["history"]:
            return None
        now = datetime.now().astimezone()
        mode = self._classify_mode(b)
        baseline = self._baseline_sigma(b, state, now)
        current = self._current_sigma(state, now)
        return APBaseline(
            bssid=b,
            location=self._location(b),
            mode=mode,
            samples=len(state["history"]),
            baseline_sigma=None if baseline is None else round(baseline, 1),
            current_sigma=None if current is None else round(current, 1),
            last_rssi=state["last_rssi"],
        )

    def aggregate_sigma(self, now: datetime) -> tuple[str, float | None, datetime | None]:
        """One-line summary for the Diagnostics ``Environment`` row.

        Returns a tuple ``(label, sigma, last_event_at)`` where
        ``label`` is ``stable`` / ``active`` / ``quiet`` per the
        spec. The σ value is the maximum current σ across all
        non-ignored APs, since one busy AP is the data point the
        user actually wants surfaced (averaging would smooth it
        away). ``last_event_at`` is the most recent event time
        across all APs, or ``None``.
        """
        now = _aware(now)
        max_sigma = None
        last_event = None
        any_active = False
        for bssid, state in self._state.items():
            if self._classify_mode(bssid) == "ignored":
                continue
            current = self._current_sigma(state, now)
            if current is not None:
                if max_sigma is None or current > max_sigma:
                    max_sigma = current
                if current >= self._spike_min_db:
                    any_active = True
            ev = state["last_event_at"]
            if ev is not None and (last_event is None or ev > last_event):
                last_event = ev
        # Calibration distinguishes 'quiet' (verified empty room) from
        # 'stable' (adaptive baseline says nothing is stirring). With
        # no calibration we can only say 'stable' / 'active'.
        if any_active:
            label = "active"
        elif self._calibration:
            label = "quiet"
        else:
            label = "stable"
        return label, (None if max_sigma is None else round(max_sigma, 1)), last_event

    # ---------- internals ----------

    def _classify_mode(self, bssid: str) -> str:
        """Decide which fusion bucket this AP belongs to.

        Calibration overrides the live median: a calibrated AP sticks
        with the bucket the calibration baseline placed it in, which
        keeps a quiet 5 GHz AP from oscillating between co_located
        and spatial_channel as the radio drifts at the band edge.
        """
        cal = self._calibration.get(bssid)
        if isinstance(cal, dict) and "rssi_mean" in cal:
            try:
                rssi = float(cal["rssi_mean"])
            except (TypeError, ValueError):
                rssi = self._median_rssi.get(bssid)  # type: ignore[assignment]
        else:
            rssi = self._median_rssi.get(bssid)
        if rssi is None:
            return "spatial_channel"   # no data yet — assume mid-band
        if rssi >= CO_LOCATED_RSSI:
            return "co_located"
        if rssi >= IGNORE_BELOW_RSSI:
            return "spatial_channel"
        return "ignored"

    def _effective_spike_window(self, state: dict) -> timedelta:
        """Adapt the spike window to the AP's observed sampling cadence.

        The associated AP is sampled at ~1 Hz (5 samples per 5 s window).
        Neighbor APs arrive only on scan ticks (~7 s cadence), so a fixed
        5 s window can never accumulate 3 samples. When the median
        inter-sample gap exceeds half the configured spike window, widen
        the effective window to ``median_gap * 3.5`` (capped at one-third
        of the baseline window) so neighbor σ stays computable.
        """
        history = list(state["history"])
        base_s = self._spike_window.total_seconds()
        if len(history) < 3:
            return self._spike_window
        tail = history[-12:]
        gaps = [
            (tail[i][0] - tail[i - 1][0]).total_seconds()
            for i in range(1, len(tail))
            if (tail[i][0] - tail[i - 1][0]).total_seconds() > 0
        ]
        if len(gaps) < 2:
            return self._spike_window
        med_gap = statistics.median(gaps)
        if med_gap <= base_s / 2.0:
            return self._spike_window
        max_s = max(base_s, self._baseline_window.total_seconds() / 3.0)
        return timedelta(seconds=min(max_s, max(base_s, med_gap * 3.5)))

    def _current_sigma(self, state: dict, now: datetime) -> float | None:
        """σ over the last effective spike window."""
        window = self._effective_spike_window(state)
        cutoff = now - window
        recent = [rssi for ts, rssi in state["history"] if ts >= cutoff]
        if len(recent) < 3:
            return None
        return statistics.pstdev(recent)

    def _baseline_sigma(
        self, bssid: str, state: dict, now: datetime
    ) -> float | None:
        """Adaptive trailing-window σ baseline, or calibration override.

        With calibration: returns the recorded ``rssi_stddev``.
        Without: median σ across consecutive effective-spike-window
        chunks of the trailing baseline window.
        """
        cal = self._calibration.get(bssid)
        if isinstance(cal, dict):
            stddev = cal.get("rssi_stddev")
            if (
                not isinstance(stddev, bool)
                and isinstance(stddev, (int, float))
                and math.isfinite(stddev)
                and stddev >= 0
            ):
                return float(stddev)
        history = state["history"]
        if len(history) < 4:
            return None
        window = self._effective_spike_window(state)
        # Walk the window in non-overlapping chunks of `window` and take
        # the median chunk-σ as the baseline, excluding the current spike
        # window so the burst cannot dilute itself into its own baseline.
        spike_cutoff = now - window
        chunks: list[float] = []
        chunk: list[int] = []
        chunk_start = history[0][0]
        for ts, rssi in history:
            if ts >= spike_cutoff:
                break
            if ts - chunk_start > window:
                if len(chunk) >= 3:
                    chunks.append(statistics.pstdev(chunk))
                chunk = []
                chunk_start = ts
            chunk.append(rssi)
        if len(chunk) >= 3:
            chunks.append(statistics.pstdev(chunk))
        if not chunks:
            return None
        return statistics.median(chunks)

    def _duration_above_threshold(self, state: dict, now: datetime) -> float:
        """How long the current excursion has been above ``spike_min_db``.

        Walks backwards from the most recent sample, checking the trailing
        effective spike window at each timestamp until σ drops below
        ``spike_min_db`` (or fewer than 3 samples remain). Caps at
        ``baseline_window_s``.
        """
        history = list(state["history"])
        if len(history) < 3:
            return 0.0
        window = self._effective_spike_window(state)
        earliest_above: datetime | None = None
        for idx in range(len(history) - 1, -1, -1):
            t_end = history[idx][0]
            cutoff = t_end - window
            win_vals = [
                rssi for ts, rssi in history[: idx + 1] if ts >= cutoff
            ]
            if len(win_vals) < 3:
                break
            if statistics.pstdev(win_vals) >= self._spike_min_db:
                earliest_above = t_end
            else:
                break
        if earliest_above is None:
            return 0.0
        return min(
            max(0.0, (now - earliest_above).total_seconds()),
            self._baseline_window.total_seconds(),
        )

    def _location(self, bssid: str) -> str:
        return self._inventory.resolve(bssid) or cluster_label(bssid)


def load_calibration(path: Path | str | None = None) -> dict:
    """Read a diting-baseline.json file, or return ``{}`` on miss.

    Path defaults to ``./diting-baseline.json`` per the spec. The
    file format is a flat ``{bssid: {rssi_mean, rssi_stddev,
    sample_count}}`` mapping; everything is best-effort, missing keys
    silently fall through to the adaptive baseline at runtime.
    """
    if path is None:
        path = Path("diting-baseline.json")
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        with p.open() as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict] = {}
    for bssid, entry in data.items():
        if not isinstance(bssid, str) or not isinstance(entry, dict):
            continue
        out[bssid.lower()] = entry
    return out


def write_calibration(
    samples_by_bssid: dict[str, list[int]],
    path: Path | str | None = None,
) -> Path:
    """Persist a captured calibration baseline to disk.

    ``samples_by_bssid`` maps each BSSID to the raw integer RSSI
    readings observed during calibration. We compute mean / stddev /
    count and write a flat dictionary to
    ``./diting-baseline.json`` (or the override path).
    """
    if path is None:
        path = Path("diting-baseline.json")
    p = Path(path)
    payload: dict[str, dict] = {}
    for bssid, samples in samples_by_bssid.items():
        if not samples:
            continue
        clean = [int(s) for s in samples]
        payload[bssid.lower()] = {
            "rssi_mean": round(statistics.mean(clean), 1),
            "rssi_stddev": (
                round(statistics.pstdev(clean), 2) if len(clean) > 1 else 0.0
            ),
            "sample_count": len(clean),
        }
    atomic_write_text(p, json.dumps(payload, indent=2, sort_keys=True), mode=0o600)
    return p
