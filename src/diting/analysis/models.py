"""Data models and constants for offline JSONL log analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# ---------- model ----------

@dataclass(frozen=True, slots=True)
class Insight:
    """One rule-derived observation about the log.

    ``severity`` is ``info`` | ``note`` | ``warn`` — purely
    a hint for the renderer's colour / icon choice. ``todo``
    is the actionable line shown under the observation; empty
    string means the insight is informational only.
    """
    severity: str
    title: str
    detail: str
    todo: str = ""


@dataclass(frozen=True, slots=True)
class NetworkAggregate:
    """Per-network event-count breakdown for the cross-session view."""
    network_label: str   # "Meituan (5G)" or "(unknown network)"
    bssid: str | None
    total: int
    counts_by_type: dict[str, int]
    ssid: str | None = None


@dataclass(frozen=True, slots=True)
class DailyCount:
    """One day's event count + rolling 7-day average."""
    date: str           # ISO YYYY-MM-DD
    total: int
    rolling_7d_avg: float


@dataclass(frozen=True, slots=True)
class TopBSSID:
    bssid: str
    label: str          # AP name + alias / cluster
    roam_count: int
    stir_count: int


@dataclass(frozen=True, slots=True)
class TopBLE:
    identifier: str
    label: str          # vendor + name when available
    seen_count: int


@dataclass(frozen=True, slots=True)
class TopLAN:
    mac: str
    label: str          # vendor + bonjour name + IP
    rotation_count: int


@dataclass(frozen=True, slots=True)
class TopContributors:
    bssids: tuple[TopBSSID, ...]
    ble_identifiers: tuple[TopBLE, ...]
    lan_hosts: tuple[TopLAN, ...]


# ---------- temporal / population (enrich-temporal-analysis) ----------

# A capture this long counts as a "long-timeline run" — temporal analysis
# enables on span alone, not just multi-file / --since. A 13 h overnight
# log IS a long-timeline run.
_LONG_SPAN = timedelta(hours=2)
# Dwell band edges (seconds): a pass-by vs a lingering vs a fixture.
_DWELL_TRANSIENT_S = 120        # < 2 min
_DWELL_RESIDENT_S = 1800        # >= 30 min
# A category's activity is "concentrated" when its busiest few hours hold
# at least this share of the total.
_CONCENTRATION_HOURS = 3
_CONCENTRATION_SHARE = 0.6
# A device "present across most of the span" (>= this fraction of the
# spanned hours, with a small floor) reads as a fixture/regular.
_RESIDENT_HOURS_FRAC = 0.5
_RESIDENT_HOURS_FLOOR = 3
# Scene → the band of hours that scene expects to be quiet. Activity here
# is more noteworthy than the same activity in-hours.
_EXPECTED_QUIET_HOURS = {
    "office": range(0, 6),       # overnight in an office
    "home": range(10, 17),       # the workday at home
}


@dataclass(frozen=True, slots=True)
class DwellSummary:
    """seen→left dwell distribution for BLE devices over the log."""
    n: int
    p50_s: float
    p90_s: float
    transient: int      # dwell < _DWELL_TRANSIENT_S
    lingering: int      # in between
    resident: int       # dwell >= _DWELL_RESIDENT_S


@dataclass(frozen=True, slots=True)
class PopulationSummary:
    """Distinct PHYSICAL BLE devices over the log, keyed on the stable
    familiarity ladder (never the rotating `identifier`)."""
    distinct_devices: int
    residents: int          # present across most of the spanned hours
    passersby: int          # seen in exactly one hour
    unkeyable_sightings: int  # sightings with no stable identity (honest)


@dataclass(frozen=True, slots=True)
class HourlyRhythm:
    """One category's distribution across the 24 hours of the day."""
    category: str
    peak_hour: int
    peak_count: int
    quiet_hour: int
    quiet_count: int
    top_hours_share: float   # share of total in the busiest _CONCENTRATION_HOURS
    total: int

    @property
    def concentrated(self) -> bool:
        return self.top_hours_share >= _CONCENTRATION_SHARE


# Maps each monitor in the session_meta manifest to the event types it
# produces, so the negative-space reader can say "monitor active, 0 events".
_MONITOR_EVENT_TYPES: dict[str, tuple[str, ...]] = {
    "wifi": ("roam",),
    "ble": ("ble_device_seen",),
    "lan": ("lan_host_seen", "lan_host_left", "lan_host_dhcp_rotation"),
    "latency": ("latency_spike", "loss_burst"),
    "rf_stir": ("rf_stir",),
}


@dataclass(frozen=True, slots=True)
class CoverageSummary:
    """Monitoring-coverage manifest (from session_meta) + the observed event
    count per signal, so the renderer can frame silence as 'monitored & quiet'
    vs 'not observed'. (capture/analyze-observability.)"""
    monitors: dict[str, Any]            # the raw manifest
    permissions: dict[str, Any]
    signal_events: dict[str, int]       # signal → observed event count


@dataclass(frozen=True, slots=True)
class ConnectionQualitySummary:
    """Steady-state link quality aggregated from link_state + link_sample
    `quality` objects."""
    ssid: str | None
    bssid: str | None
    security: str | None
    channel: int | None
    channel_band: str | None
    phy_mode: str | None
    rssi_p50: int | None
    rssi_min: int | None
    rssi_max: int | None
    snr_p50: int | None
    samples: int


@dataclass(frozen=True, slots=True)
class NeighborSummary:
    """Latest scan-neighborhood reading from scan_summary events."""
    neighbor_count: int | None
    co_channel_count: int | None
    current_channel: int | None
    samples: int


# Heartbeat / metadata records excluded from the T4 off-hours activity ratio
# so a 24x7 capture's periodic link_sample / scan_summary lines don't falsely
# read as overnight human/device activity.
_OFF_HOURS_IGNORED_TYPES = frozenset({
    "session_meta",
    "link_sample",
    "scan_summary",
})


@dataclass(frozen=True, slots=True)
class Report:
    """Aggregated stats + insights for a log (or merged set of logs)."""
    path: str
    span_start: datetime | None
    span_end: datetime | None
    total_events: int
    counts_by_type: dict[str, int]
    associations: list[tuple[str | None, str | None]]   # (ssid, bssid)
    roams: int
    band_switches: int
    inter_ap_roams: int
    disassociates: int
    stir_count: int
    stir_modes: dict[str, int]
    stir_confidences: dict[str, int]
    stir_locations: dict[str, int]
    stir_sigma_min: float | None
    stir_sigma_max: float | None
    stir_sigma_p50: float | None
    latency_spike_count: int
    latency_spike_by_target: dict[str, int]
    latency_spike_max_rtt: float | None
    loss_burst_count: int
    loss_burst_max_pct: float | None
    router_loss_burst_count: int = 0
    network_changes: list[tuple[str | None, str | None]] = field(
        default_factory=list,
    )
    distinct_router_ips: tuple[str, ...] = ()
    insights: list[Insight] = field(default_factory=list)
    # ---------- cross-session (A2) ----------
    # Source files that fed this report. Single-element list for
    # legacy single-file callers; longer when shell expanded a glob.
    source_paths: tuple[str, ...] = ()
    # `--since` filter that was applied; None for unfiltered runs.
    since: timedelta | None = None
    # Aggregations — only populated when source_paths > 1 OR since
    # is set. The renderer gates the cross-session blocks on these
    # being non-empty so single-file no-since callers see the legacy
    # report unchanged.
    hour_of_day: dict[int, dict[str, int]] = field(default_factory=dict)
    day_of_week_x_hour: tuple[tuple[int, ...], ...] = ()
    per_network: tuple[NetworkAggregate, ...] = ()
    daily_trend: tuple[DailyCount, ...] = ()
    top_contributors: TopContributors | None = None
    # ---------- session_meta (scene awareness) ----------
    # Scenes observed across the input session(s). Empty tuple when no
    # session_meta line was found (pre-scene-aware capture). Single-
    # element tuple for one consistent scene; multi-element when a
    # glob spans different scenes (`Scenes: 3 × home, 1 × office`).
    scenes: tuple[str, ...] = ()
    # Map of scene → source ("cli" / "env" / "default") observed in
    # input session_meta. When the same scene was set multiple times
    # via different sources across input files, the most specific
    # source wins (cli > env > default).
    scene_sources: dict[str, str] = field(default_factory=dict)
    # Observed env counters from session_meta lines, used to enrich
    # the LLM scene-context paragraph with concrete numbers
    # ("observed BSSID count ~80"). Populated from per-event data,
    # not from session_meta itself.
    observed_bssid_count: int = 0
    observed_ble_identifier_count: int = 0
    # ---------- temporal / population (enrich-temporal-analysis) ----------
    # Populated alongside the cross-session aggregations (same gate, now
    # also fired by a long span). Empty / None on short single-session runs.
    ble_dwell: DwellSummary | None = None
    ble_population: PopulationSummary | None = None
    hourly_rhythms: dict[str, "HourlyRhythm"] = field(default_factory=dict)
    co_peaks: tuple[tuple[int, tuple[str, ...]], ...] = ()
    # ---------- observability (analyze-observability) ----------
    # Synthesized from the capture-context / capture-sampling fields. None
    # when the source log predates them (graceful for old captures).
    coverage: "CoverageSummary | None" = None
    connection_quality: "ConnectionQualitySummary | None" = None
    neighbors: "NeighborSummary | None" = None


# Event-type families surfaced as separate daily-trend sparklines.
_FAMILY_WIFI = {"roam", "rf_stir"}
_FAMILY_LINK = {"latency_spike", "loss_burst", "link_state"}
_FAMILY_BLE = {"ble_device_seen", "ble_device_left"}
_FAMILY_BONJOUR = {"bonjour_service_seen", "bonjour_service_left"}
_FAMILY_LAN = {"lan_host_seen", "lan_host_left", "lan_host_dhcp_rotation"}

# Public so tests can iterate in stable order.
EVENT_FAMILIES = (
    ("wifi", _FAMILY_WIFI),
    ("link", _FAMILY_LINK),
    ("ble", _FAMILY_BLE),
    ("bonjour", _FAMILY_BONJOUR),
    ("lan", _FAMILY_LAN),
)

