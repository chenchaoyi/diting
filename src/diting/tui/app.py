"""Textual TUI application controller for diting.

Composes the live multi-view terminal listening post (Wi-Fi, BLE, Bonjour, LAN)
from modular submodules:

- :mod:`diting.tui.styles` — shared modal CSS builders
- :mod:`diting.tui.formatters` — pure table/diagnostic/detail formatters
- :mod:`diting.tui.event_formatters` — event-strip, Events modal & sparkline formatters
- :mod:`diting.tui.panels` — main-screen panel widgets, header & grouped footer
- :mod:`diting.tui.info_modals` — Help, Events, Basics & Companion modal screens
- :mod:`diting.tui.detail_modals` — Wi-Fi, BLE, Bonjour, LAN & confirmation modals
- :mod:`diting.tui.scoring` — link score, channel recommendation & AP grouping
- :mod:`diting.tui.list_panel` — shared BaseListPanel & view tabs

Re-exports extracted symbols for backward compatibility with direct
``from diting.tui.app import ...`` callers.
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.css.query import NoMatches
from textual.widget import Widget

from .._watchdog import SilenceClock, WatchdogConfig, maybe_notify
from ..backend import WiFiBackend
from ..ble import BLEDevice, BLEHistory, BLEPoller
from ..daemon_pool import run_daemon
from ..environment import APBaseline, EnvironmentMonitor
from ..event_log import EventLogger, build_monitors_manifest
from ..events import (
    BLEDeviceLeftEvent,
    BLEDeviceSeenEvent,
    BonjourServiceLeftEvent,
    BonjourServiceSeenEvent,
    EventRing,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LossBurstEvent,
)
from ..familiarity import FamiliarityStore
from ..i18n import t
from ..insights import InsightEngine, format_insight_summary
from ..latency import LatencyAggregate
from ..models import Connection, ScanResult
from ..network import NetworkInventory, lookup_ap_vendor
from ..poller import ConnectionUpdate, RoamEvent, ScanUpdate, WiFiPoller
from ..threats import ThreatEngine
from .detail_modals import (
    _PROBE_CONSENT_COOLDOWN_S,
    BLEDetailScreen,
    BonjourDetailScreen,
    JoinConfirmScreen,
    LANDetailScreen,
    LANProbeConsentScreen,
    WifiDetailScreen,
)
from .event_formatters import (
    _BLE_EVENT_VENDOR_MAX,
    _MODE_PRIORITY,
    _CensusFold,
    _aggregate_baselines,
    _baseline_table,
    _ble_event_is_silent,
    _ble_event_vendor_label,
    _ble_seen_name_label,
    _ev_ts,
    _event_format_line,
    _events_filter_match,
    _events_newest_first,
    _fold_at_launch_census,
    _format_ble_device_left_event,
    _format_ble_device_seen_event,
    _format_bonjour_service_left_event,
    _format_bonjour_service_seen_event,
    _format_census_summary,
    _format_insight_event,
    _format_lan_host_dhcp_rotation_event,
    _format_lan_host_left_event,
    _format_lan_host_seen_event,
    _format_latency_spike_event,
    _format_link_state_event,
    _format_loss_burst_event,
    _format_rf_stir_event,
    _format_roam_event,
    _group_consecutive_ble_seen,
    _mode_label,
    _roam_event_ssid_segment,
    _sigma_sparkline,
)
from .formatters import (
    _BLE_VENDOR_DISPLAY,
    _BLE_VENDOR_DISPLAY_NORM,
    _COL_AP,
    _COL_BAND,
    _COL_BLE_AGO,
    _COL_BLE_ID,
    _COL_BLE_NAME,
    _COL_BLE_RSSI,
    _COL_BLE_SERVICES,
    _COL_BLE_SIGNAL,
    _COL_BLE_VENDOR,
    _COL_BSSID,
    _COL_CH,
    _COL_LAN_AGE,
    _COL_LAN_CHIP,
    _COL_LAN_CLASS,
    _COL_LAN_IP,
    _COL_LAN_MAC,
    _COL_LAN_NAME,
    _COL_LAN_STAR,
    _COL_LAN_VENDOR,
    _COL_MDNS_AGE,
    _COL_MDNS_HOST,
    _COL_MDNS_NAME,
    _COL_MDNS_SERVICES,
    _COL_MDNS_VENDOR,
    _COL_RSSI,
    _COL_SEC,
    _COL_SIGNAL,
    _COL_SSID,
    _COL_WIDTH,
    _NEW_CHIP_GRACE_S,
    _NEW_CHIP_WINDOW_S,
    _REAL_NAME_PREFIXES,
    _ROTATING_ID_RE,
    _VENDOR_SERIAL_NAME_RE,
    _ble_age_text,
    _ble_categories_line,
    _ble_closest_line,
    _ble_connected_line,
    _ble_connected_row_line,
    _ble_diagnostic_lines,
    _ble_display_label,
    _ble_header_line,
    _ble_label_summary,
    _ble_row_line,
    _ble_section_header,
    _ble_services_summary,
    _ble_vendors_line,
    _ble_visible_line,
    _bonjour_age_text,
    _bonjour_borrow_vendor,
    _bonjour_by_host_rows,
    _bonjour_diagnostic_lines,
    _bonjour_group_hosts,
    _bonjour_header_line,
    _bonjour_row_key,
    _bonjour_row_line,
    _channel_hint,
    _en_bssid_word,
    _environment_diagnostic_line,
    _environment_lines,
    _environment_warnings_line,
    _fit_vendor,
    _fmt,
    _format_duration_short,
    _format_presence_line,
    _format_reachable,
    _format_reason_clause,
    _free_space_distance_m,
    _group_header,
    _header_line,
    _health_line,
    _hex_dump,
    _is_enterprise,
    _kv_line,
    _lan_age_text,
    _lan_diagnostic_lines,
    _lan_header_line,
    _lan_row_line,
    _link_diagnostic_line,
    _link_target_text,
    _looks_like_rotating_id,
    _norm_vendor_key,
    _normalize_bonjour_host,
    _presence_age_text,
    _recommendations_line,
    _rssi_color,
    _rssi_sparkline,
    _rssi_text,
    _scan_line,
    _scan_row_key,
    _scan_row_keys,
    _score_line,
    _security_badge,
    _short_vendor,
    _signal_bar,
    _strip_service_suffix,
    _tx_max_row_value,
    _visible_networks_line,
)
from .info_modals import (
    BasicsScreen,
    CompanionScreen,
    EventsScreen,
    HelpScreen,
    _basics_content,
    _help_content,
)
from .list_panel import (
    VIEW_CYCLE,
    BaseListPanel,
    _LOGO_MARK_ART,
    _view_display_name,
    _view_tabs_border_title,
)
from .panels import (
    BLEPanel,
    BonjourPanel,
    BrandHeader,
    ConnectionPanel,
    EnvironmentPanel,
    EventsPanel,
    GroupedFooter,
    LANPanel,
    ScanPanel,
    _LogoMark,
    _TitleStack,
)
from .scoring import (
    _APGroup,
    _band_bucket,
    _band_counts,
    _best_roam_candidate,
    _best_same_ssid_candidate,
    _country_codes,
    _current_channel_load,
    _group_by_ap,
    _link_score,
    _merge_current,
    _recommended_channel,
    _score_style,
)

def _import_bonjour_poller():
    """Lazy module-import wrapper for `asyncio.to_thread`.

    The first import of `diting.mdns` transitively loads the
    `zeroconf` package and its dependencies (~200 – 500 ms on a
    cold interpreter). Calling this from a worker thread keeps the
    asyncio event loop responsive while the import runs.

    Module-scope rather than a method so `to_thread` does not need
    to capture `self` (avoiding accidental cross-thread access to
    App state during the import).
    """
    from ..mdns import BonjourPoller
    return BonjourPoller


class DitingApp(App):
    """Top-level Textual app.

    Layout, view-toggle, modal lifecycle, and footer-grouping
    contracts are pinned in ``openspec/specs/tui-shell/spec.md``.
    Per-panel content contracts live in their respective capability
    specs (``wifi-scanning``, ``bluetooth-scanning``, ``link-health``,
    ``environment-monitor``, ``events``, ``ble-detail-modal``).
    """

    CSS = """
    Screen { layout: vertical; }
    Screen.-short-screen ConnectionPanel {
        max-height: 5;
        overflow-y: auto;
    }
    Screen.-short-screen EnvironmentPanel {
        min-height: 3;
        max-height: 4;
        overflow-y: auto;
    }
    Screen.-short-screen EventsPanel {
        height: 4;
    }
    """
    # Binding descriptions go through ``t()`` at class-define time so
    # the command palette (Ctrl+P) and any other Textual-driven UI sees
    # localised strings. The visible footer is rendered separately by
    # GroupedFooter, which overrides the layout entirely. cli.main()
    # calls i18n.set_lang() before lazy-importing tui, so by the time
    # this BINDINGS list is built the catalog is final.
    BINDINGS = [
        Binding("q", "quit", t("Quit")),
        Binding("p", "toggle_pause", t("Pause")),
        Binding("r", "rescan", t("Rescan")),
        Binding("s", "cycle_sort", t("Sort")),
        Binding("n", "toggle_view", t("Toggle Wi-Fi / BLE / Bonjour / LAN view")),
        Binding("z", "toggle_zoom", t("Zoom")),
        Binding("c", "reroam", t("Re-roam")),
        Binding("m", "show_events", t("Events")),
        Binding("question_mark", "show_help", t("Help")),
        Binding("b", "show_basics", t("Basics")),
        Binding("k", "show_companion", t("Companion")),
        Binding("w,W", "show_weekly_report", t("Weekly Report"), show=False),
        # Row-select / inspect bindings — shared by all three list views.
        # Hidden from the footer (show=False) so the grouped footer stays
        # single-line; the keys are listed in the help modal. ``priority=
        # True`` is required because every list panel inherits from
        # VerticalScroll, which binds up / down / enter to its own
        # scroll-the-content handlers. The single ``select_prev`` /
        # ``select_next`` / ``inspect_selected`` actions dispatch on the
        # active view, so the binding is safe across views.
        Binding("up", "select_prev", show=False, priority=True),
        Binding("down", "select_next", show=False, priority=True),
        Binding("enter,i", "inspect_selected", show=False, priority=True),
        # Uppercase P — public-scene one-shot LAN active-probe consent.
        # Hidden from the footer; only active when on the LAN view
        # AND scene is public AND DITING_LAN_PROBE is unset. All
        # three gates are enforced in action_open_lan_probe_consent.
        Binding("P", "open_lan_probe_consent", show=False),
        # Esc restores a zoomed panel. Hidden, and gated by
        # check_action to "a panel is maximized on the default
        # screen", so it never shadows a modal's own Esc binding
        # (modal screens consume Esc before App bindings run).
        Binding("escape", "unzoom", show=False),
    ]

    def __init__(
        self,
        backend: WiFiBackend,
        inv: NetworkInventory,
        *,
        scan_interval: float = 7.0,
        ble_helper_path: str | None = None,
        ble_presence_gate_s: float = 5.0,
        scene: str = "home",
        scene_source: str = "default",
        enable_latency: bool = True,
        enable_environment: bool = True,
        enable_mdns: bool = True,
        enable_lan: bool = True,
        calibration_path: str | None = None,
        event_log_path: str | None = None,
        notify: bool = False,
        lan_active_probe: bool = True,
        lan_upnp_fetch: bool = True,
        familiarity_store_path: str | None = None,
    ) -> None:
        super().__init__()
        self._backend = backend
        self._inv = inv
        self._poller = WiFiPoller(backend, scan_interval=scan_interval)
        self._enable_latency = enable_latency
        self._enable_environment = enable_environment
        self._enable_mdns = enable_mdns
        self._enable_lan = enable_lan
        self._calibration_path = calibration_path
        self._notify_enabled = notify
        self._watchdog_cfg: WatchdogConfig | None = (
            WatchdogConfig.from_env() if notify else None
        )
        self._silence_clock: SilenceClock | None = (
            SilenceClock(self._watchdog_cfg.silence_window_s)
            if self._watchdog_cfg is not None else None
        )
        # JSONL event log shared with `diting monitor`. None ⇒
        # disabled; opt in via --log PATH or DITING_LOG=PATH so
        # users do not get surprised by silent disk writes.
        self._event_logger = (
            EventLogger.to_path(event_log_path) if event_log_path
            else EventLogger.disabled()
        )
        # Familiarity / baseline store. Built only when a path is wired
        # (the CLI passes the default; tests + the snapshot harness leave
        # it None so they touch no on-disk state). When present, seen
        # events get classified against the persisted history and left
        # events fold their dwell. Always-on in real runs — the baseline
        # has to keep accruing for later phases regardless of --log.
        self._familiarity_store: FamiliarityStore | None = None
        if familiarity_store_path:
            try:
                self._familiarity_store = FamiliarityStore(familiarity_store_path)
                self._event_logger.set_familiarity_store(self._familiarity_store)
            except Exception:
                self._familiarity_store = None
        self._familiarity_flush_timer = None
        # Live insight engine (Phase 2b/2c). It taps the logger as an observer
        # so it sees the enriched payloads (familiarity + salience already
        # stamped); a periodic timer drains fired insights through the normal
        # ring + log + notify path. Always on — it is hermetic + bounded.
        self._insight_engine = InsightEngine()
        self._event_logger.add_observer(self._insight_engine.observe)
        self._insight_timer = None
        # Threat engine (Phase 3): the defensive-security tier, fed off the same
        # observer tap and drained on the same collect timer. Emits
        # critical-severity threat insights (evil_twin / deauth_storm /
        # follows_you).
        self._threat_engine = ThreatEngine()
        self._event_logger.add_observer(self._threat_engine.observe)
        # Companion forwarding (opt-in via `diting companion pair`). When
        # paired, the sink taps the logger's observer so it forwards the
        # exact dict each JSONL line carries; unpaired, this is None and
        # nothing (including pynacl) loads on the hot path.
        self._companion_sink = None
        self._companion_flush_timer = None
        self._companion_flush_inflight = False
        self._camera_driver = None
        self._camera_timer = None
        self._camera_tick_inflight = False
        self._feedback_poll_mono = 0.0
        self._lan_snapshot_throttle = None
        from ..daemon import is_daemon_running
        self._daemon_active, _ = is_daemon_running()
        from ..outage_log import OutageStore, OutageTracker
        self._outage_tracker = OutageTracker(
            None if self._daemon_active else OutageStore()
        )
        try:
            if not self._daemon_active:
                from ..companion import runtime as _companion_runtime
                self._companion_sink = _companion_runtime.build_sink()
        except Exception:
            self._companion_sink = None
        self._desktop_status_throttle = None
        if self._companion_sink is not None:
            if self._familiarity_store is not None:
                self._companion_sink.set_familiarity(self._familiarity_store)
            self._event_logger.set_observer(self._companion_sink.offer)
            self._desktop_status_throttle = _companion_runtime.DesktopStatusThrottle()
            self._camera_driver = _companion_runtime.make_camera_driver(
                self._companion_sink,
                on_feedback=_companion_runtime.make_feedback_handler(
                    self._familiarity_store,
                    sink=self._companion_sink,
                    active_subnet_provider=self._active_lan_subnet,
                    on_lan_refresh=self._trigger_remote_lan_refresh,
                    on_lan_dirty=self._publish_cached_lan_snapshot,
                    on_checkup_run=self._run_remote_checkup,
                ),
            )
        # Session header — written immediately so any subsequent
        # emit_* lands AFTER the session_meta line. Synchronously
        # fetch the current connection ONCE here (before the
        # WiFiPoller's async loop has had a chance to publish its
        # first snapshot) so SSID + gateway_ip carry the actual
        # at-launch values rather than null. Pre-v1.7.1 the call
        # ran before the first poll completed, so every session_meta
        # reported `ssid: null` / `gateway_ip: null` even when the
        # user was associated — broke the analyzer's "session
        # started on AP X" timeline. `get_connection()` is sync
        # and cheap; failure (no Wi-Fi yet, helper not ready) is
        # absorbed as None so the no-Wi-Fi path keeps working.
        try:
            startup_conn = backend.get_connection()
        except Exception:
            startup_conn = None
        startup_ssid = startup_conn.ssid if startup_conn else None
        startup_gateway = startup_conn.router_ip if startup_conn else None
        try:
            _perm = backend.permission_state()
        except Exception:
            _perm = None
        _perms: dict[str, str] = {}
        if _perm is not None:
            _perms["location"] = _perm
        if ble_helper_path is not None:
            from .. import permission as _perm_mod
            _bt_perm = _perm_mod.probe_bluetooth_readonly(ble_helper_path)
            if _bt_perm is not None:
                _perms["bluetooth"] = _bt_perm
        self._event_logger.emit_session_meta(
            scene=scene,
            scene_source=scene_source,
            ssid=startup_ssid,
            gateway_ip=startup_gateway,
            # The TUI runs the full stack — Wi-Fi scan + BLE (when a helper
            # is present) + LAN sweep + latency + rf_stir — gated by the
            # same flags that wire up the consumers below.
            monitors=build_monitors_manifest(
                scan_interval_s=scan_interval,
                ble=ble_helper_path is not None,
                ble_gate_s=ble_presence_gate_s,
                lan=lan_active_probe,
                latency=enable_latency,
                rf_stir=enable_environment,
            ),
            permissions=_perms or None,
        )
        self._event_log_path = event_log_path
        # Per-(event_type, target) last-emit monotonic timestamp,
        # used to throttle spike / burst events that would
        # otherwise fire every probe-tick during sustained loss.
        # The user's overnight log had 90 loss_burst entries in 3
        # minutes against a stale gateway — the underlying signal
        # is one incident, not 90.
        self._last_event_at: dict[tuple[str, str], float] = {}
        # LatencyPoller / EnvironmentMonitor lazy-init in on_mount so
        # tests / preview captures that disable them with the kwargs
        # above don't pay the import / state cost.
        self._latency_poller = None  # set in on_mount
        self._environment_monitor: EnvironmentMonitor | None = None
        # Most recent aggregates rendered by the Diagnostics panel.
        self._latency_gw_agg: LatencyAggregate | None = None
        self._latency_wan_agg: LatencyAggregate | None = None
        # Unified events ring buffer + sparkline history (for the
        # modal's last-hour σ chart). On real live CLI launches
        # (`familiarity_store_path` wired), pre-seed recent high-signal
        # daemon events from `~/.diting/logs/daemon-events.jsonl` so the
        # Events panel and `m` modal immediately reflect recent history
        # instead of opening blank. Hermetic tests & `tui_snapshot.py`
        # leave `familiarity_store_path=None`, staying 100% deterministic.
        self._events_ring: EventRing = EventRing()
        if familiarity_store_path and not os.environ.get("DITING_NO_HISTORY_SEED"):
            try:
                from ..history_log import load_recent_tui_seed_events

                self._events_ring.extend(load_recent_tui_seed_events())
            except Exception:  # noqa: BLE001 — fail-soft
                pass
        # σ history feeding the m-modal's last-hour sparkline. Stored
        # as (timestamp, σ) and pruned by absolute age — entries older
        # than the sparkline window (1 h) are dropped on every append.
        # We deliberately do NOT use a fixed maxlen because the call
        # cadence varies with how many APs the scan turns up; a maxlen
        # of N would silently shrink the visible window when the
        # cadence rises.
        self._sigma_history: list[tuple[datetime, float]] = []
        # Last time we appended a sparkline sample, used to throttle
        # appends to at most one per ~minute. Without this, the 1 Hz
        # connection poll would fill the deque inside ~2 min and the
        # "Last hour σ" chart would only ever show the most recent
        # ~2 min of data.
        self._sigma_last_at: datetime | None = None
        # The BLE poller spawns diting-tianer ble-scan as a long-
        # running subprocess. If no helper path is supplied, the poller
        # surfaces a permission_state of "unavailable" and yields
        # empty snapshots — the BLE panel then renders a placeholder
        # rather than crashing the TUI.
        helper_path = ble_helper_path
        if helper_path is None:
            helper_path = getattr(backend, "_helper_path", None) or ""
        self._ble_poller: BLEPoller | None = None
        self._ble_helper_path = helper_path
        self._ble_presence_gate_s = ble_presence_gate_s
        # Active scene + how it was resolved (cli / env / default).
        # Threaded into the title-bar chip and into the JSONL session
        # header. Fixed at startup; never mutates during a session.
        self._scene = scene
        self._scene_source = scene_source
        # LAN active-probe resolution (scene default + env var).
        # Threaded into the LANInventoryPoller when lazily constructed.
        # Fixed at startup; never mutates during a session.
        self._lan_active_probe = lan_active_probe
        self._lan_upnp_fetch = lan_upnp_fetch
        # Latest BLE snapshot — kept fresh in the background regardless
        # of which view is active so toggling is instant. Two parallel
        # buffers: advertising (RSSI-sorted, post-merge) and connected
        # (alphabetic, no fuzzy-merge — schema-3 retrieveConnectedPeripherals).
        self._latest_ble: list[BLEDevice] = []
        self._latest_ble_connected: list[BLEDevice] = []
        self._ble_permission_state: str = "unknown"
        # Selection cursor for the BLE list. Tracks by identifier rather
        # than by index so a re-sort or a row dropping out doesn't yank
        # the cursor onto a different device. None until the user moves
        # the cursor for the first time; ``i`` / ``enter`` with no
        # selection inspects the strongest-signal advertising row as a
        # convenience default.
        self._ble_selected_id: str | None = None
        self._ble_sort_mode: str = "rssi"
        # Selection cursor for the Wi-Fi scan list. Keyed by the value
        # _scan_row_key() returns (lowercase-stripped BSSID, falling back
        # to ssid#channel when BSSID is TCC-redacted). Same tracking
        # discipline as ``_ble_selected_id``: keep selection stable
        # across re-sort, clear when the target leaves the snapshot.
        self._wifi_selected_key: str | None = None
        # Selection cursor for the Bonjour service list. Keyed by
        # _bonjour_row_key() (the RFC 6763 ``<instance>.<service-type>``
        # form, unique on the local link).
        self._bonjour_selected_key: str | None = None
        # Per-device RSSI history, fed once per BLE snapshot. The
        # detail modal pulls it for the sparkline; the BLE table
        # itself does not consume it (the smoothed-EMA RSSI on
        # BLEDevice already covers row-sort stability).
        self._ble_history: BLEHistory = BLEHistory()
        # View mode cycles through 'wifi' → 'ble' → 'mdns' via `n`.
        # All three panels are mounted; we flip widget.display rather
        # than mount/unmount so the widget tree stays stable for tests
        # and the swap is instantaneous on key press.
        self._view_mode: str = "wifi"
        # mDNS / Bonjour discovery is lazy — the poller is instantiated
        # on first transition into the mDNS view, not at mount time.
        # Users who never press `n` past BLE never pay the import or
        # background-thread cost.
        self._mdns_poller = None  # set in _ensure_mdns_poller()
        # Guards _ensure_mdns_poller against firing twice in the gap
        # between the prewarm worker starting and `_mdns_poller`
        # being assigned. Cleared once the assignment lands.
        self._mdns_starting: bool = False
        self._latest_mdns: list = []
        # `j`-binding join intent. None when no join is in flight;
        # `(ssid, deadline)` while we're waiting for either the
        # poller to confirm the new association OR the helper to
        # report failure. The deadline (~10 s after confirm) makes
        # sure a hung helper doesn't leave the `(joining…)` modal
        # annotation stuck. Cleared by `_consume_events`'s
        # ConnectionUpdate handler on a successful association, by
        # `_dispatch_wifi_join` on a non-success outcome, and by
        # the modal's own render path past the deadline.
        self._app_joining_to: tuple[str, datetime] | None = None
        self._wifi_join_inflight: bool = False
        self._reroam_inflight: bool = False
        self._paused = False
        # Cache the most recent *non-empty* scan. CoreWLAN's throttle
        # produces empty results periodically; replacing the panel with
        # an empty list every time would make it flicker between 0 and
        # the real list, which is just noise to the user.
        self._cached_scan: list[ScanResult] = []
        self._last_successful_scan_at: float | None = None
        self._latest_bssid: str | None = None
        # Latest Connection — merged into the scan list as a synthetic
        # row when CoreWLAN's scan omits the currently associated AP
        # (it usually does; the OS treats scan as "find roam targets",
        # not "list everything").
        self._latest_connection: Connection | None = None
        # Scan-list sort mode — toggled by the 's' binding. 'ap' (the
        # default) groups by physical AP with a per-group summary line;
        # 'signal' falls back to a flat RSSI-sorted list with the
        # current AP pinned. The grouped view is more readable on dense
        # corporate networks where one AP broadcasts many BSSIDs.
        self._sort_mode: str = "ap"
        # Bonjour-side sort cycle. `service` (default) is one row per
        # (host, service-type) pair. `by-host` collapses all of a
        # host's announces into a single row with the services column
        # comma-joined. Cycled via `s` while the view is `mdns`.
        self._bonjour_sort_mode: str = "service"
        # LAN inventory — lazy-constructed on first transition into
        # the LAN view (fourth `n` press). Default-on; no env-var
        # gate. State mirrors the Bonjour pattern.
        self._lan_inventory_poller = None
        self._lan_inventory_starting: bool = False
        self._latest_lan: object | None = None  # LANInventoryUpdate
        self._lan_selected_mac: str | None = None
        # Persist the active EventsScreen category filter across reopens.
        self._events_filter: str = "all"
        # Header shows `diting v<version>` so users always know the
        # running version without pressing a key. __version__ is
        # sourced from importlib.metadata at package import; falls
        # back to "0+unknown" on unusual install layouts.
        from .. import __version__ as _diting_version
        self.title = f"diting v{_diting_version}"
        self.sub_title = self._build_subtitle()

    def compose(self) -> ComposeResult:
        yield BrandHeader(id="brand-header")
        yield ConnectionPanel(id="conn")
        yield EnvironmentPanel(id="env")
        yield ScanPanel(id="scan")
        yield BLEPanel(id="ble")
        yield BonjourPanel(id="mdns")
        yield LANPanel(id="lan")
        yield EventsPanel(id="roam")
        yield GroupedFooter(id="footer")

    async def on_mount(self) -> None:
        # The BLE / mDNS / LAN panels share the same vertical slot as
        # the Wi-Fi scan panel; only one is visible at a time. Hide
        # the other three on mount so the default 'wifi' view shows
        # the scan panel.
        self.query_one("#ble", BLEPanel).display = False
        self.query_one("#mdns", BonjourPanel).display = False
        self.query_one("#lan", LANPanel).display = False
        self._sync_short_screen_class()
        # EnvironmentMonitor: instantiated on mount so tests can opt
        # out via enable_environment=False (preview captures, smoke
        # tests). Calibration is loaded lazily from the configured
        # path; missing file means adaptive baseline only.
        if self._enable_environment:
            from ..environment import load_calibration
            cal = load_calibration(self._calibration_path)
            self._environment_monitor = EnvironmentMonitor(
                inventory=self._inv, calibration=cal,
            )
        self.run_worker(
            self._consumer_guard(self._consume_events()),
            exclusive=True, name="poller",
        )
        if self._ble_helper_path:
            self._ble_poller = BLEPoller(
                self._ble_helper_path,
                presence_gate_s=self._ble_presence_gate_s,
            )
            self.run_worker(
                self._consumer_guard(self._consume_ble_events()),
                exclusive=False, name="ble-poller",
            )
        # LatencyPoller starts after we have a known gateway IP — the
        # first ConnectionUpdate primes _latest_connection.router_ip.
        # We schedule the boot worker here regardless so it can come
        # online as soon as the IP shows up.
        if self._enable_latency:
            self.run_worker(
                self._consumer_guard(self._consume_latency_events()),
                exclusive=False,
                name="latency",
            )
        # Pre-warm Bonjour as soon as the TUI mounts. The earlier
        # "first time leaving Wi-Fi" trigger gave the source build
        # enough window to absorb the `from .mdns import ...` import
        # in `asyncio.to_thread`, but the PyInstaller-frozen binary's
        # PyiFrozenImporter holds the GIL for the entire 1-2 s of
        # decompression — `asyncio.to_thread` doesn't help there
        # because the worker thread isn't actually I/O-blocked. By
        # kicking off the prewarm at mount, the wifi view's reading
        # time amortises the cost across both builds. The gate in
        # `_ensure_mdns_poller` stays idempotent, so the explicit
        # call from `action_toggle_view` (kept for safety) is a
        # no-op after this.
        self._ensure_mdns_poller()
        # Drain the companion relay queue periodically (off the UI thread)
        # and refresh the header chip with the queue state.
        if self._companion_sink is not None:
            self._companion_flush_timer = self.set_interval(
                3.0, self._companion_flush,
            )
        # Drive a remote-camera session (watches live camera_enabled on disk
        # and makes zero network requests while off).
        if self._companion_sink is not None:
            self._camera_timer = self.set_interval(
                1.0, self._companion_camera_tick,
            )
        # Persist the familiarity baseline periodically so a hard kill
        # (no on_unmount) loses at most one window of accrual.
        if self._familiarity_store is not None:
            self._familiarity_flush_timer = self.set_interval(
                60.0, self._familiarity_flush,
            )
        # Drain the insight engine periodically. An insight is a summary, not a
        # keystroke — a ~20 s cadence is plenty and keeps the engine off the
        # hot emit path.
        self._insight_timer = self.set_interval(20.0, self._collect_insights)

    async def _collect_insights(self) -> None:
        """Pull fired insights + threats from the two engines and route each
        through the normal surface: the Events ring + panel, the JSONL log, and
        (for note/warn/critical) a macOS notification."""
        try:
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            insights = self._insight_engine.collect(now) + self._threat_engine.collect(now)
            for ev in insights:
                self._events_ring.push(ev)
                try:
                    self.query_one("#roam", EventsPanel).append_event(ev, self._inv)
                except Exception:
                    pass
                self._event_logger.emit_insight(ev)
                summary = format_insight_summary(ev.code, ev.detail)
                await self._maybe_notify(
                    {
                        "type": "insight",
                        "code": ev.code,
                        "severity": ev.severity,
                        "summary": summary,
                    },
                    target=ev.code,
                )
        except Exception:
            pass

    async def _familiarity_flush(self) -> None:
        store = self._familiarity_store
        if store is None:
            return
        # Same fail-soft contract as the on_unmount flush: baseline
        # persistence is best-effort and must never crash the monitor.
        try:
            await run_daemon(store.flush)
        except Exception:
            pass

    def action_show_companion(self) -> None:
        self.push_screen(CompanionScreen())

    def action_show_weekly_report(self) -> None:
        from .info_modals import WeeklyReportScreen
        self.push_screen(WeeklyReportScreen())

    def _reload_companion(self) -> None:
        """Rebuild the companion sink from the current pairing state and
        (re)attach the logger observer — so pairing / unpairing from the
        in-TUI modal takes effect live, without a restart. Re-checks
        `is_daemon_running()` so an active background daemon always keeps
        ownership of companion sync."""
        from ..daemon import is_daemon_running

        self._daemon_active, _ = is_daemon_running()
        sink = None
        if not self._daemon_active:
            try:
                from ..companion import runtime as _companion_runtime
                sink = _companion_runtime.build_sink()
            except Exception:
                sink = None
        self._apply_companion_sink(sink)

    def _apply_companion_sink(self, sink) -> None:
        """Attach ``sink`` (or detach when ``None``) and sync timers, logger
        observer, camera driver, and subtitle."""
        old_sink = self._companion_sink
        self._companion_sink = sink
        if old_sink is not None and old_sink is not sink:
            close_old = getattr(old_sink, "close", None)
            if callable(close_old):
                try:
                    close_old()
                except Exception:
                    pass
        if sink is not None and self._familiarity_store is not None:
            sink.set_familiarity(self._familiarity_store)
        self._event_logger.set_observer(sink.offer if sink is not None else None)
        if sink is not None:
            if self._companion_flush_timer is None:
                self._companion_flush_timer = self.set_interval(
                    3.0, self._companion_flush,
                )
        elif self._companion_flush_timer is not None:
            self._companion_flush_timer.stop()
            self._companion_flush_timer = None
        # Stop any active camera stream before replacing the driver (covers
        # unpair, re-pair, and toggling camera off in the modal) — offloaded
        # to a daemon worker so pump.join() never stalls the UI thread.
        old_driver = self._camera_driver
        self._camera_driver = None
        if old_driver is not None:
            async def _stop_old_driver(drv=old_driver) -> None:
                try:
                    await run_daemon(drv.stop, "companion reload")
                except Exception:
                    pass

            self.run_worker(_stop_old_driver(), exclusive=False, name="camera-stop")
        # Rebuild the camera/feedback driver from the new pairing.
        from ..companion import runtime as _companion_runtime
        self._desktop_status_throttle = (
            _companion_runtime.DesktopStatusThrottle() if sink is not None else None
        )
        self._camera_driver = (
            _companion_runtime.make_camera_driver(
                sink,
                on_feedback=_companion_runtime.make_feedback_handler(
                    self._familiarity_store,
                    sink=sink,
                    active_subnet_provider=self._active_lan_subnet,
                    on_lan_refresh=self._trigger_remote_lan_refresh,
                    on_lan_dirty=self._publish_cached_lan_snapshot,
                    on_checkup_run=self._run_remote_checkup,
                ),
            )
            if sink is not None else None
        )
        if sink is not None:
            if self._camera_timer is None:
                self._camera_timer = self.set_interval(
                    1.0, self._companion_camera_tick,
                )
        elif self._camera_timer is not None:
            self._camera_timer.stop()
            self._camera_timer = None
        if self.is_mounted:
            new_sub = self._build_subtitle()
            if new_sub != self.sub_title:
                self.sub_title = new_sub

    def _is_companion_revoked(self, sink) -> bool:
        if getattr(sink, "is_unpaired", None) and sink.is_unpaired():
            return True
        client = getattr(sink, "client", None)
        return bool(getattr(client, "auth_rejected", False))

    async def _companion_flush(self) -> None:
        cur_daemon = getattr(self, "_daemon_active", None)
        if cur_daemon is not None:
            from ..daemon import is_daemon_running

            daemon_now, _ = is_daemon_running()
            if daemon_now != cur_daemon:
                self._reload_companion()
                return
        sink = self._companion_sink
        if sink is None or self._companion_flush_inflight:
            return
        if self._is_companion_revoked(sink):
            self._apply_companion_sink(None)
            return
        self._maybe_offer_tui_desktop_status(sink)
        if sink.client.pending:
            self._companion_flush_inflight = True
            try:
                await run_daemon(sink.flush, 16, deadline_s=2.5)
            except Exception:
                pass
            finally:
                self._companion_flush_inflight = False
        if self._companion_sink is sink and self._is_companion_revoked(sink):
            self._apply_companion_sink(None)
            return
        if self.is_mounted:
            new_sub = self._build_subtitle()
            if new_sub != self.sub_title:
                self.sub_title = new_sub

    async def _companion_camera_tick(self) -> None:
        """One remote-camera driver step (drain commands + capture/forward a
        frame), run off the UI thread since it does blocking GET / subprocess
        / POST work. Watches live ``camera_enabled`` on disk so external
        ``diting companion camera on/off`` takes effect without restarting."""
        cur_daemon = getattr(self, "_daemon_active", None)
        if cur_daemon is not None:
            from ..daemon import is_daemon_running

            daemon_now, _ = is_daemon_running()
            if daemon_now != cur_daemon:
                self._reload_companion()
                return
        sink = self._companion_sink
        if sink is None or self._camera_tick_inflight:
            return
        try:
            refresher = getattr(sink, "refresh_camera_enabled", None)
            enabled = bool(refresher()) if callable(refresher) else False
        except Exception:
            return
        if self._is_companion_revoked(sink):
            self._apply_companion_sink(None)
            return
        driver = self._camera_driver
        if not enabled:
            if driver is not None and driver.active:
                self._camera_tick_inflight = True
                try:
                    await run_daemon(driver.stop, "camera disabled")
                except Exception:
                    pass
                finally:
                    self._camera_tick_inflight = False
            import time as _time
            now_mono = _time.monotonic()
            from ..companion import runtime as _companion_runtime
            if now_mono - self._feedback_poll_mono < _companion_runtime.FEEDBACK_POLL_INTERVAL_S:
                return
            self._feedback_poll_mono = now_mono
        if driver is None:
            try:
                from ..companion import runtime as _companion_runtime
                driver = _companion_runtime.make_camera_driver(
                    sink,
                    on_feedback=_companion_runtime.make_feedback_handler(
                        self._familiarity_store,
                        sink=sink,
                        active_subnet_provider=self._active_lan_subnet,
                        on_lan_refresh=self._trigger_remote_lan_refresh,
                        on_lan_dirty=self._publish_cached_lan_snapshot,
                        on_checkup_run=self._run_remote_checkup,
                    ),
                )
            except Exception:
                return
            self._camera_driver = driver
            if driver is None:
                return
        self._camera_tick_inflight = True
        try:
            await run_daemon(driver.tick)
        except Exception:
            pass  # a transient capture/relay error must never crash the TUI
        finally:
            self._camera_tick_inflight = False

    def on_unmount(self) -> None:
        # Stop app-level timers first so no tick races with teardown.
        for attr in (
            "_companion_flush_timer",
            "_camera_timer",
            "_familiarity_flush_timer",
            "_insight_timer",
        ):
            timer = getattr(self, attr, None)
            if timer is not None:
                try:
                    timer.stop()
                except Exception:
                    pass
                setattr(self, attr, None)
        # Stop any live remote-camera stream FIRST so its `camera_session`
        # (`phase="stopped"`) audit event is enqueued before closing the sink.
        had_live_camera = False
        if self._camera_driver is not None:
            had_live_camera = bool(
                getattr(self._camera_driver, "_active", False)
                or getattr(self._camera_driver, "_stream", None) is not None
            )
            try:
                self._camera_driver.stop("tui exit")
            except Exception:
                pass
            self._camera_driver = None
        if self._companion_sink is not None:
            if had_live_camera:
                flush = getattr(self._companion_sink, "flush", None)
                if callable(flush):
                    try:
                        flush(4, deadline_s=0.5)
                    except Exception:
                        pass
            close = getattr(self._companion_sink, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
        # Flush + close the JSONL log on TUI exit so the file is
        # complete and other processes can read it cleanly.
        try:
            self._event_logger.close()
        except Exception:
            pass
        # Final familiarity flush so a clean quit isn't lossy.
        if self._familiarity_store is not None:
            try:
                self._familiarity_store.flush()
            except Exception:
                pass
        # Stop all background pollers independently so one failure never leaks
        # the remaining subprocesses or background threads.
        for attr in (
            "_latency_poller",
            "_ble_poller",
            "_mdns_poller",
            "_lan_inventory_poller",
        ):
            poller = getattr(self, attr, None)
            if poller is not None:
                try:
                    poller.stop()
                except Exception:
                    pass

    async def _consumer_guard(self, coro) -> None:
        """Run an event-consumer coroutine, absorbing the teardown race.

        Textual's test-context shutdown (``run_test().__aexit__``)
        unmounts the screen's children while a consumer worker may
        still be draining queued events; its next ``query_one`` then
        raises ``NoMatches`` and fails the whole run (seen in CI as
        ``NoMatches('#conn')``). The fixed panels never unmount in a
        running app — view cycling only toggles ``display`` — so a
        ``NoMatches`` inside a consumer can only mean teardown: end
        the worker quietly. Every other exception still propagates so
        genuine bugs (a typo'd selector included, while panels are
        mounted) keep failing loudly.
        """
        try:
            await coro
        except NoMatches:
            pass

    async def _consume_events(self) -> None:
        async for event in self._poller.events():
            if self._paused:
                continue
            if isinstance(event, ConnectionUpdate):
                self._latest_connection = event.connection
                self._latest_bssid = (
                    event.connection.bssid if event.connection else None
                )
                # Clear the `(joining…)` annotation as soon as the
                # poller sees the new association land. We match on
                # SSID rather than BSSID because the helper's
                # `associate(...)` does not pin BSSID; the OS may
                # land on a different radio of the same ESS.
                joining = self._app_joining_to
                if (
                    joining is not None
                    and event.connection is not None
                    and event.connection.ssid == joining[0]
                ):
                    self._app_joining_to = None
                    self._sync_open_detail_modal()
                self.query_one("#conn", ConnectionPanel).update_connection(
                    event.connection, self._inv
                )
                # Mirror the connection edge into the JSONL log
                # (no-op when --log is not enabled). Idempotent:
                # the logger filters internally to only emit on
                # associate / disassociate transitions. Pass the
                # AP vendor (manufacturer resolved from BSSID OUI)
                # so the log carries the brand context needed to
                # tell home-router from office-AP at a glance.
                self._event_logger.emit_connection_update(
                    event.connection,
                    vendor=lookup_ap_vendor(
                        event.connection.bssid
                        if event.connection else None
                    ),
                )
                self._outage_tracker.observe_link_state(
                    state=(
                        "associated"
                        if event.connection is not None
                        else "disassociated"
                    ),
                    ts=(
                        event.connection.timestamp
                        if event.connection is not None
                        else datetime.now(timezone.utc)
                    ),
                    ssid=event.connection.ssid if event.connection else None,
                    gateway_ip=(
                        event.connection.router_ip
                        if event.connection else None
                    ),
                )
                # capture-sampling: throttled periodic quality sample while
                # associated (local-only; gives an RSSI distribution over the
                # session, not just the join snapshot).
                self._event_logger.emit_link_sample(event.connection)
                # Feed the EnvironmentMonitor with the live connection
                # RSSI on every tick (1 Hz). This is the highest-rate
                # samples we get for the AP we are actually using —
                # neighbour BSSIDs piggyback off the slower scan
                # updates below.
                if (
                    self._environment_monitor is not None
                    and event.connection is not None
                    and event.connection.bssid is not None
                ):
                    self._environment_monitor.ingest(
                        event.connection.bssid,
                        event.connection.rssi_dbm,
                        event.connection.timestamp,
                        ssid=event.connection.ssid,
                    )
                    await self._collect_environment_events(
                        event.connection.timestamp, refresh_env=False,
                    )
                # Refresh the scan panel too so the synthesised row for
                # the current AP picks up live RSSI / channel changes
                # between scans (1 Hz vs 7 Hz).
                self._refresh_scan_panel()
                self._maybe_refresh_dynamic_scene(same_network=False)
            elif isinstance(event, ScanUpdate):
                if event.results:
                    self._cached_scan = event.results
                    self._last_successful_scan_at = time.monotonic()
                self._maybe_refresh_dynamic_scene(
                    same_network=True,
                    visible_bssid_count=len(event.results),
                )
                # capture-sampling: throttled neighborhood summary (local-only).
                _ch = (
                    self._latest_connection.channel
                    if self._latest_connection else None
                )
                self._event_logger.emit_scan_summary(
                    neighbor_count=len(event.results),
                    co_channel_count=_current_channel_load(
                        event.results, self._latest_connection,
                    ),
                    current_channel=_ch,
                )
                # Every BSSID seen in the scan feeds the monitor too;
                # this is what lets neighbour APs (the 'spatial channel'
                # bucket) ever build up enough samples to fire events.
                if self._environment_monitor is not None and event.results:
                    now = datetime.now().astimezone()
                    for r in event.results:
                        if r.bssid is not None:
                            self._environment_monitor.ingest(
                                r.bssid, r.rssi_dbm, r.timestamp,
                                ssid=r.ssid,
                            )
                    await self._collect_environment_events(now, refresh_env=False)
                self._refresh_scan_panel()
            elif isinstance(event, RoamEvent):
                self._events_ring.push(event)
                self.query_one("#roam", EventsPanel).append_event(event, self._inv)
                kind = (
                    "band_switch"
                    if self._inv.is_same_ap(
                        event.previous_bssid, event.new_bssid
                    )
                    else "inter_ap"
                )
                # Vendor change across a roam is the clearest
                # single signal of a physical-network crossing
                # (home → office). SSID at roam time comes from
                # the latest connection snapshot — the poller
                # always emits a ConnectionUpdate before / with
                # the RoamEvent.
                ssid = (
                    self._latest_connection.ssid
                    if self._latest_connection else None
                )
                self._event_logger.emit_roam(
                    event,
                    kind=kind,
                    ssid=ssid,
                    previous_vendor=lookup_ap_vendor(event.previous_bssid),
                    new_vendor=lookup_ap_vendor(event.new_bssid),
                    security=event.security or (
                        self._latest_connection.security
                        if self._latest_connection else None
                    ),
                )

    async def _collect_environment_events(
        self, now: datetime, *, refresh_env: bool = True,
    ) -> None:
        """Fire any pending stir events into the ring buffer + panel.

        Called on every connection/scan update; the monitor itself
        does the deduplication via per-AP cooldowns. Sparkline
        history follows along so the modal's last-hour chart picks
        up the σ value at fire time.
        """
        # ``now`` arrives from several callers (scan tick, connection
        # timestamp — including injected test backends); normalize
        # naive-as-local so the σ-history arithmetic below never mixes
        # tz-ness (the environment monitor does the same internally).
        if now.tzinfo is None:
            now = now.astimezone()
        if self._environment_monitor is None:
            return
        events = self._environment_monitor.fire_events(now)
        panel = self.query_one("#roam", EventsPanel)
        for ev in events:
            self._events_ring.push(ev)
            panel.append_event(ev, self._inv)
            self._event_logger.emit_rf_stir(ev)
            await self._maybe_notify(
                {
                    "type": "rf_stir",
                    "confidence": ev.confidence,
                    "location": ev.location,
                    "magnitude_db": round(ev.magnitude_db, 1),
                },
                target=ev.location,
            )
            # Stir events bypass the throttle — they are by definition
            # the data points users care most about preserving on the
            # sparkline. Burst events still respect the 1-h prune below.
            self._sigma_history.append((now, ev.magnitude_db))
            self._sigma_last_at = now
        # Even when nothing fires, snapshot the aggregate σ for the
        # sparkline so the chart looks alive — but at most once per
        # minute. The sparkline shows a 1 h window in 30 buckets, so
        # any cadence faster than 1/min just wastes memory and shrinks
        # the visible time range when paired with a fixed-length deque.
        label, sigma, _ = self._environment_monitor.aggregate_sigma(now)
        if sigma is not None and (
            self._sigma_last_at is None
            or (now - self._sigma_last_at) >= timedelta(seconds=58)
        ):
            self._sigma_history.append((now, sigma))
            self._sigma_last_at = now
        # Time-based prune: drop anything older than the sparkline
        # window so the list stays small even after long sessions
        # (60 entries max at 1/min).
        cutoff = now - timedelta(hours=1)
        if self._sigma_history and self._sigma_history[0][0] < cutoff:
            self._sigma_history = [
                e for e in self._sigma_history if e[0] >= cutoff
            ]
        if refresh_env and self._view_mode == "wifi":
            self._refresh_environment_panel()

    async def _consume_latency_events(self) -> None:
        """Drive a LatencyPoller, rebuilding it on network change.

        Outer loop waits for a known gateway, builds a poller,
        consumes its sample stream, and breaks back to the outer
        loop the moment ``Connection.router_ip`` shifts to a
        different value (the home → office hop the user observed
        on real-Mac smoke). The new poller picks up both the new
        gateway target AND the new WAN anchor (SCDynamicStore is
        re-read at construction), so the previous version's stuck
        ``ping 192.168.124.1`` storm after roaming away from home
        no longer happens.

        On every poller restart we emit a NetworkChangeEvent so
        the JSONL log carries an explicit segmentation marker for
        downstream analysis.
        """
        from ..latency import (
            LatencyPoller,
            detect_latency_spike,
            detect_loss_burst,
        )
        panel = self.query_one("#roam", EventsPanel)
        current_gw: str | None = None
        current_ssid: str | None = None
        current_bssid: str | None = None
        while True:
            # Wait for a gateway. First boot or after the previous
            # network dropped — sample the live connection up to
            # 30 s then retry indefinitely so the worker doesn't
            # die on a Wi-Fi outage.
            new_gw: str | None = None
            for _ in range(60):
                if (
                    self._latest_connection is not None
                    and self._latest_connection.router_ip
                ):
                    new_gw = self._latest_connection.router_ip
                    break
                await asyncio.sleep(0.5)
            if new_gw is None:
                await asyncio.sleep(5.0)
                continue

            # Network-change marker. The very first poller's
            # transition (None → first_gw) is silent; subsequent
            # transitions (gw_a → gw_b) emit a NetworkChangeEvent.
            if current_gw is not None and current_gw != new_gw:
                try:
                    self._fire_network_change(
                        previous_router_ip=current_gw,
                        new_router_ip=new_gw,
                        previous_ssid=current_ssid,
                        previous_bssid=current_bssid,
                    )
                except Exception:
                    # Isolate network-change fan-out so an unexpected UI or
                    # observer hiccup can never kill the latency worker.
                    pass
            current_gw = new_gw
            if self._latest_connection is not None:
                current_ssid = self._latest_connection.ssid
                current_bssid = self._latest_connection.bssid

            wan_override = (
                os.environ.get("DITING_LATENCY_WAN_TARGET") or ""
            ).strip() or None
            poller = LatencyPoller(
                gateway_ip=new_gw, wan_ip=wan_override,
            )
            self._latency_poller = poller

            try:
                async for sample in poller.events():
                    if self._paused:
                        continue
                    # Detect a Wi-Fi disconnect OR gateway change between
                    # samples. Stopping on disconnect avoids an endless
                    # stream of false 100% [LOSS] alerts against the old
                    # router IP while offline.
                    live_gw = (
                        self._latest_connection.router_ip
                        if self._latest_connection is not None else None
                    )
                    if not live_gw or live_gw != current_gw:
                        poller.stop()
                        if not live_gw:
                            self._latency_gw_agg = None
                            self._latency_wan_agg = None
                            if self._view_mode == "wifi":
                                self._refresh_environment_panel()
                        break
                    if self._latest_connection is not None:
                        if self._latest_connection.ssid is not None:
                            current_ssid = self._latest_connection.ssid
                        if self._latest_connection.bssid is not None:
                            current_bssid = self._latest_connection.bssid
                    # Refresh aggregates whenever a sample lands;
                    # the panel reads them on the next tick.
                    self._latency_gw_agg = poller.aggregate("router")
                    self._latency_wan_agg = poller.aggregate("wan")
                    self._outage_tracker.observe_sample(
                        target=sample.target,
                        lost=sample.lost,
                        ts=sample.ts,
                        target_ip=sample.target_ip,
                        ssid=current_ssid,
                        gateway_ip=current_gw,
                    )
                    # Spike / loss detectors over the rolling window.
                    history = list(poller._history.get(sample.target, ()))
                    if not history:
                        continue
                    in_wake_grace = self._outage_tracker.is_in_wake_grace()
                    spike = None if in_wake_grace else detect_latency_spike(history)
                    if spike is not None and spike == sample:
                        if self._should_fire_throttled(
                            "latency_spike", sample.target,
                        ):
                            agg = (
                                self._latency_gw_agg if sample.target == "router"
                                else self._latency_wan_agg
                            )
                            ev = LatencySpikeEvent(
                                timestamp=sample.ts,
                                target=sample.target,
                                target_ip=sample.target_ip,
                                rtt_ms=sample.rtt_ms or 0.0,
                                loss_pct=(agg.loss_pct or 0.0) if agg else 0.0,
                            )
                            self._events_ring.push(ev)
                            panel.append_event(ev, self._inv)
                            self._event_logger.emit_latency_spike(ev)
                            await self._maybe_notify(
                                {
                                    "type": "latency_spike",
                                    "target": ev.target,
                                    "rtt_ms": round(ev.rtt_ms, 1),
                                },
                                target=ev.target,
                            )
                    suppress_loss_burst = in_wake_grace or (
                        sample.target == "router"
                        and self._outage_tracker.should_suppress_router_loss(ts=sample.ts)
                    )
                    if (
                        not suppress_loss_burst
                        and sample.lost
                        and detect_loss_burst(history)
                    ):
                        if self._should_fire_throttled(
                            "loss_burst", sample.target,
                        ):
                            agg = (
                                self._latency_gw_agg if sample.target == "router"
                                else self._latency_wan_agg
                            )
                            lost_count = sum(1 for s in history[-5:] if s.lost)
                            ev = LossBurstEvent(
                                timestamp=sample.ts,
                                target=sample.target,
                                target_ip=sample.target_ip,
                                loss_pct=(agg.loss_pct or 0.0) if agg else 0.0,
                                lost_in_window=lost_count,
                            )
                            self._events_ring.push(ev)
                            panel.append_event(ev, self._inv)
                            self._event_logger.emit_loss_burst(ev)
                            await self._maybe_notify(
                                {
                                    "type": "loss_burst",
                                    "target": ev.target,
                                    "loss_pct": round(ev.loss_pct, 1),
                                },
                                target=ev.target,
                            )
                    if self._view_mode == "wifi":
                        self._refresh_environment_panel()
            except Exception:
                # Same pattern as the BLE consumer — a poller
                # hiccup must not tear down the TUI. Back off briefly before
                # looping so a persistent error cannot spin the CPU.
                await asyncio.sleep(2.0)
            finally:
                try:
                    poller.stop()
                except Exception:
                    pass
                if self._latency_poller is poller:
                    self._latency_poller = None

    def _should_fire_throttled(
        self, event_type: str, target: str, cooldown_s: float = 30.0,
    ) -> bool:
        """Cooldown gate for repeat events on the same target.

        Returns True if at least ``cooldown_s`` seconds have
        elapsed since the last fire of ``(event_type, target)``,
        and updates the bookkeeping. Used to collapse the
        per-3-second cascade detect_loss_burst would otherwise
        produce during a multi-minute outage. The first event in
        each cooldown window passes through; subsequent events
        within the window are silently dropped (the underlying
        signal is one ongoing incident, not many discrete ones).
        """
        now = time.monotonic()
        last = self._last_event_at.get((event_type, target))
        if last is not None and (now - last) < cooldown_s:
            return False
        self._last_event_at[(event_type, target)] = now
        return True

    async def _maybe_notify(self, payload: dict, *, target: str) -> None:
        if not self._notify_enabled:
            return
        assert self._silence_clock is not None
        assert self._watchdog_cfg is not None
        await maybe_notify(
            payload,
            target=target,
            clock=self._silence_clock,
            config=self._watchdog_cfg,
        )

    def _fire_network_change(
        self,
        *,
        previous_router_ip: str | None,
        new_router_ip: str | None,
        previous_ssid: str | None = None,
        previous_bssid: str | None = None,
    ) -> None:
        """Push one NetworkChangeEvent into the ring + log + panel.

        Called by the latency consumer when the gateway IP shifts
        between probes. Snapshots the current connection's SSID
        and BSSID so the event payload is self-contained for log
        readers — the previous-network values come from the
        latency consumer's cached state.
        """
        from ..events import NetworkChangeEvent
        new_ssid = (
            self._latest_connection.ssid
            if self._latest_connection else None
        )
        new_bssid = (
            self._latest_connection.bssid
            if self._latest_connection else None
        )
        ev = NetworkChangeEvent(
            timestamp=datetime.now().astimezone(),
            previous_router_ip=previous_router_ip,
            new_router_ip=new_router_ip,
            previous_ssid=previous_ssid,
            new_ssid=new_ssid,
            previous_bssid=previous_bssid,
            new_bssid=new_bssid,
        )
        self._events_ring.push(ev)
        try:
            self.query_one("#roam", EventsPanel).append_event(ev, self._inv)
        except Exception:
            pass
        self._event_logger.emit_network_change(ev)
        self._outage_tracker.observe_network_change(
            ts=ev.timestamp,
            ssid=new_ssid,
            gateway_ip=new_router_ip,
        )
        # Clear stale previous-subnet LAN hosts so old-network inventory never
        # lingers after commuting across networks; trigger an immediate sweep.
        self._latest_lan = None
        self._lan_selected_mac = None
        if self._lan_inventory_poller is not None and callable(
            getattr(self._lan_inventory_poller, "force_now", None)
        ):
            self._lan_inventory_poller.force_now()
        if self._view_mode == "lan":
            self._refresh_lan_panel()
        self._maybe_refresh_dynamic_scene(same_network=False)
        # Re-record currently-active BLE devices in the new location epoch so a
        # continuously carried tracker triggers `follows_you` without needing
        # to TTL-expire and re-appear.
        if self._threat_engine is not None and self._latest_ble:
            from ..ble import service_data_identity
            from ..familiarity import familiarity_key
            active_payloads: list[dict[str, object]] = []
            for d in self._latest_ble:
                fkey = familiarity_key(
                    "ble",
                    manufacturer_hex=d.manufacturer_hex,
                    vendor_id=d.vendor_id,
                    name=d.name,
                    service_data_id=service_data_identity(d.service_data),
                    vendor=d.vendor,
                )
                sid = self._event_logger._stable_id(fkey)
                p: dict[str, object] = {
                    "identifier": d.identifier,
                    "device_type": d.type,
                    "name": d.name,
                    "vendor": d.vendor,
                }
                if sid:
                    p["stable_id"] = sid
                if self._familiarity_store is not None and fkey:
                    p["familiarity"] = self._familiarity_store.classify(fkey)
                active_payloads.append(p)
            self._threat_engine.observe_active_ble(active_payloads)
        # Reset latency aggregates so the diagnostics line does
        # not keep showing the old network's RTT until the new
        # poller produces samples.
        self._latency_gw_agg = None
        self._latency_wan_agg = None
        # Reset event-throttle bookkeeping so the first spike or
        # loss-burst on the new network fires immediately rather
        # than being suppressed by the cooldown left over from
        # the old network's incident.
        self._last_event_at.clear()
        if self._mdns_poller is not None:
            self._mdns_poller.reset_network()

    def _maybe_refresh_dynamic_scene(
        self,
        *,
        same_network: bool = False,
        visible_bssid_count: int | None = None,
    ) -> bool:
        """Re-evaluate unpinned scene on Wi-Fi transitions in the live TUI."""
        from .. import lan_probes as _lan_probes
        from .. import scene as _scene_mod
        from ..cli import args as _cli_args

        if self._scene_source in (_scene_mod.SOURCE_CLI, _scene_mod.SOURCE_ENV):
            return False
        conn = self._latest_connection
        if conn is None:
            return False
        bssid_n = (
            visible_bssid_count
            if visible_bssid_count is not None
            else len(getattr(self, "_cached_scan", None) or ())
        )
        resolved = _cli_args._resolve_dynamic_scene_for_connection(
            conn,
            visible_bssid_count=bssid_n,
            current_scene=self._scene,
            same_network=same_network,
        )
        if resolved is None:
            return False
        new_scene, new_source = resolved
        self._scene_source = new_source
        if new_scene == self._scene:
            return False
        self._scene = new_scene
        _scene_mod.set_scene(new_scene)
        defaults = _scene_mod.scene_defaults(new_scene)
        if not (os.environ.get("DITING_BLE_PRESENCE_GATE") or "").strip():
            new_gate = float(defaults.get("ble_presence_gate_s", 5.0))
            if self._ble_poller is not None and hasattr(self._ble_poller, "_presence_gate_s"):
                self._ble_poller._presence_gate_s = new_gate
        if not (os.environ.get("DITING_LAN_PROBE") or "").strip():
            new_probe = _lan_probes.resolve_lan_active_probe(
                scene_default=bool(defaults.get("lan_active_probe", True)),
            )
            self._lan_active_probe = new_probe
            if self._lan_inventory_poller is not None and hasattr(
                self._lan_inventory_poller, "_active_probe_enabled"
            ):
                self._lan_inventory_poller._active_probe_enabled = new_probe
        return True

    async def _consume_ble_events(self) -> None:
        """Drain BLE snapshots from the poller into the BLE panel.

        Runs in parallel with the Wi-Fi consumer so toggling between
        views is instantaneous — both data streams update internal
        state regardless of which view is currently visible.
        """
        if self._ble_poller is None:
            return
        try:
            async for event in self._ble_poller.events():
                if self._paused:
                    self._ble_poller.drain_transitions()
                    continue
                # Drain transition events emitted during this tick
                # BEFORE the snapshot is processed — they belong to
                # the same `now` the snapshot was built against.
                for t_ev in self._ble_poller.drain_transitions():
                    self._events_ring.push(t_ev)
                    self.query_one("#roam", EventsPanel).append_event(
                        t_ev, self._inv,
                    )
                    if isinstance(t_ev, BLEDeviceSeenEvent):
                        self._event_logger.emit_ble_device_seen(t_ev)
                    elif isinstance(t_ev, BLEDeviceLeftEvent):
                        self._event_logger.emit_ble_device_left(t_ev)
                self._latest_ble = event.devices
                self._latest_ble_connected = event.connected
                self._ble_permission_state = event.permission_state
                # Record one sample per device per snapshot so the
                # detail modal's sparkline has something to draw.
                # Connected peripherals have no RSSI; BLEHistory
                # silently drops those.
                snap_ids: set[str] = set()
                for d in event.devices:
                    snap_ids.add(d.identifier)
                    self._ble_history.record(
                        d.identifier, d.last_seen, d.rssi_dbm,
                    )
                for d in event.connected:
                    snap_ids.add(d.identifier)
                # Prune history for devices that have left the
                # snapshot — keeps memory bounded across long
                # sessions in busy environments.
                self._ble_history.expire(snap_ids)
                self._refresh_ble_panel()
                self._sync_open_detail_modal(BLEDetailScreen)
        except Exception:
            # Don't let a poller hiccup tear down the whole TUI.
            pass

    def _ensure_mdns_poller(self) -> None:
        """Lazy-start the BonjourPoller + its consumer task.

        Two callers:
        - `action_toggle_view` triggers this the first time the user
          leaves Wi-Fi (toward BLE or mDNS). Pre-warming on the BLE
          step means by the time they hit mDNS the poller is already
          initialised, which removes the ~300 ms – 1 s pause users
          previously saw on the second `n` press.
        - The consumer task's exception path resets state then
          (optionally) lets a future `n` press call this again to
          rebuild a dead poller.

        Idempotent. The actual work — `from .mdns import BonjourPoller`
        (slow first import) and `BonjourPoller()` — runs on a worker
        thread via `asyncio.to_thread`, so this method returns to the
        UI thread synchronously.
        """
        if not self._enable_mdns or self._mdns_poller is not None or self._mdns_starting:
            return
        self._mdns_starting = True
        self.run_worker(
            self._consumer_guard(self._consume_mdns_events()),
            exclusive=False, name="mdns-poller",
        )

    async def _consume_mdns_events(self) -> None:
        """Prewarm + drain. Both heavy stages (the `diting.mdns`
        import and the `Zeroconf()` socket setup inside
        `_start_browser`) run on a worker thread so the asyncio
        event loop stays responsive across view switches.

        On any unexpected error the poller is torn down and
        `_mdns_poller` is reset to None so the next `n` press can
        rebuild it.
        """
        try:
            BonjourPoller = await run_daemon(_import_bonjour_poller)
            poller = BonjourPoller()
            self._mdns_poller = poller
        finally:
            self._mdns_starting = False
        try:
            async for snap in poller.events():
                if self._paused:
                    poller.drain_transitions()
                    continue
                # Drain transition events accumulated during this
                # tick (Bonjour add / remove / TTL).
                for t_ev in poller.drain_transitions():
                    self._events_ring.push(t_ev)
                    self.query_one("#roam", EventsPanel).append_event(
                        t_ev, self._inv,
                    )
                    if isinstance(t_ev, BonjourServiceSeenEvent):
                        self._event_logger.emit_bonjour_service_seen(t_ev)
                    elif isinstance(t_ev, BonjourServiceLeftEvent):
                        self._event_logger.emit_bonjour_service_left(t_ev)
                self._latest_mdns = snap.devices
                if self._view_mode == "mdns":
                    self._refresh_mdns_panel()
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception:
            pass
        finally:
            try:
                poller.stop()
            except Exception:
                pass
            if self._mdns_poller is poller:
                self._mdns_poller = None

    def _refresh_mdns_panel(self) -> None:
        try:
            panel = self.query_one("#mdns", BonjourPanel)
        except Exception:
            return
        # Prune stale selection same as Wi-Fi / BLE (using the active
        # sort mode's key space so `by-host` host keys aren't pruned).
        if self._bonjour_selected_key is not None:
            keys = set(self._bonjour_ordered_keys())
            if self._bonjour_selected_key not in keys:
                self._bonjour_selected_key = None
        if not panel.display:
            return
        # Build the LAN-by-IP index once per render and hand it as a
        # closure to the panel — turns "(unknown)" Bonjour rows into
        # OUI-resolved vendors when the LAN side has the same IP.
        lan_idx = self._lan_index_by_ip()
        panel.update_devices(
            self._latest_mdns,
            selected_key=self._bonjour_selected_key,
            sort_mode=self._bonjour_sort_mode,
            lan_lookup=(lan_idx.get if lan_idx else None),
        )
        if self._view_mode == "mdns":
            self._refresh_environment_panel()

    def _ensure_lan_inventory_poller(self) -> None:
        """Lazy-start the LANInventoryPoller + its consumer task.

        Triggered the first time ``action_toggle_view`` lands on the
        LAN view (fourth `n` press). Idempotent — second + call is a
        no-op once the poller is constructed.
        """
        if (
            not self._enable_lan
            or self._lan_inventory_poller is not None
            or self._lan_inventory_starting
        ):
            return
        self._lan_inventory_starting = True
        self.run_worker(
            self._consumer_guard(self._consume_lan_inventory_events()),
            exclusive=False,
            name="lan-inventory",
        )

    async def _consume_lan_inventory_events(self) -> None:
        """Prewarm + drain. Mirrors ``_consume_mdns_events``: the
        poller's events() generator yields one ``LANInventoryUpdate``
        per sweep tick; the consumer caches it and refreshes the
        panel when the user is on the LAN view.

        On any unexpected error the poller is torn down and
        ``_lan_inventory_poller`` is reset to None so the next ``n``
        press can rebuild it.
        """
        try:
            from ..lan import LANInventoryPoller
            poller = LANInventoryPoller(
                connection_provider=lambda: self._latest_connection,
                bonjour_poller_provider=lambda: self._mdns_poller,
                active_probe_enabled=self._lan_active_probe,
                upnp_fetch_enabled=self._lan_upnp_fetch,
            )
            self._lan_inventory_poller = poller
        finally:
            self._lan_inventory_starting = False
        # Refresh the subtitle now that the poller exists — the "sweep
        # Ns" segment depends on _lan_inventory_poller being non-None.
        if self._view_mode == "lan":
            self.sub_title = self._build_subtitle()
        try:
            async for update in poller.events():
                if self._paused:
                    poller.drain_transitions()
                    continue
                # Drain transition events emitted during this sweep
                # (new host / dhcp rotation / departed host).
                for t_ev in poller.drain_transitions():
                    self._events_ring.push(t_ev)
                    self.query_one("#roam", EventsPanel).append_event(
                        t_ev, self._inv,
                    )
                    if isinstance(t_ev, LANHostSeenEvent):
                        seen_payload = self._event_logger.emit_lan_host_seen(t_ev)
                        if seen_payload is not None:
                            await self._maybe_notify(
                                seen_payload,
                                target=f"lan:{t_ev.mac.lower()}",
                            )
                    elif isinstance(t_ev, LANHostLeftEvent):
                        self._event_logger.emit_lan_host_left(t_ev)
                    elif isinstance(t_ev, LANHostDHCPRotationEvent):
                        self._event_logger.emit_lan_host_dhcp_rotation(t_ev)
                self._latest_lan = update
                if self._companion_sink is not None and update.hosts:
                    from ..companion.lan_bridge import (
                        LanSnapshotThrottle,
                        build_lan_snapshot_payload,
                    )
                    if self._lan_snapshot_throttle is None:
                        self._lan_snapshot_throttle = LanSnapshotThrottle()
                    conn = self._latest_connection
                    self._lan_snapshot_throttle.maybe_publish(
                        self._companion_sink,
                        build_lan_snapshot_payload(
                            update.hosts,
                            subnet=update.subnet,
                            gateway_ip=conn.router_ip if conn else None,
                            ssid=conn.ssid if conn else None,
                            familiarity=self._familiarity_store,
                        ),
                    )
                if self._view_mode == "lan":
                    self._refresh_lan_panel()
                    # Modal-sync so the open detail tracks the latest
                    # snapshot (preserves selection across re-sort).
                    self._sync_open_detail_modal(LANDetailScreen)
                    # Refresh subtitle so the [probing] chip drops off
                    # after the consented one-shot sweep completes.
                    # The poller clears _one_shot_probe_armed inside
                    # _do_sweep_and_emit before yielding; by the time
                    # we land here the flag is False.
                    self.sub_title = self._build_subtitle()
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception:
            pass
        finally:
            try:
                poller.stop()
            except Exception:
                pass
            if self._lan_inventory_poller is poller:
                self._lan_inventory_poller = None

    def _refresh_lan_panel(self) -> None:
        try:
            panel = self.query_one("#lan", LANPanel)
        except Exception:
            return
        if (
            self._lan_selected_mac is not None
            and self._latest_lan is not None
        ):
            macs = {h.mac for h in self._latest_lan.hosts}
            if self._lan_selected_mac not in macs:
                self._lan_selected_mac = None
        if not panel.display:
            return
        chip_anchor = (
            getattr(self._lan_inventory_poller, "_constructed_at", None)
            if self._lan_inventory_poller is not None
            else None
        )
        panel.update_hosts(
            self._latest_lan,
            selected_mac=self._lan_selected_mac,
            chip_anchor=chip_anchor,
        )
        if self._view_mode == "lan":
            self._refresh_environment_panel()

    def _ble_sorted_advertising(self) -> list[BLEDevice]:
        devs = list(self._latest_ble)
        mode = getattr(self, "_ble_sort_mode", "rssi")
        if mode == "seen":
            devs.sort(
                key=lambda d: (
                    d.last_seen,
                    d.rssi_smooth if d.rssi_smooth is not None else (d.rssi_dbm or -200),
                ),
                reverse=True,
            )
        elif mode == "vendor":
            devs.sort(
                key=lambda d: (
                    0 if d.vendor else 1,
                    (d.vendor or "").lower(),
                    -(d.rssi_smooth if d.rssi_smooth is not None else (d.rssi_dbm or -200)),
                ),
            )
        elif mode == "name":
            devs.sort(
                key=lambda d: (
                    0 if (d.name or d.type or d.device_class) else 1,
                    (d.name or d.type or d.device_class or "").lower(),
                    -(d.rssi_smooth if d.rssi_smooth is not None else (d.rssi_dbm or -200)),
                ),
            )
        return devs

    def _refresh_ble_panel(self) -> None:
        try:
            panel = self.query_one("#ble", BLEPanel)
        except Exception:
            return
        ordered_adv = self._ble_sorted_advertising()
        if self._ble_selected_id is not None:
            valid_ids = (
                {d.identifier for d in self._latest_ble_connected}
                | {d.identifier for d in ordered_adv}
            )
            if self._ble_selected_id not in valid_ids:
                self._ble_selected_id = None
        if not panel.display:
            return
        panel.update_devices(
            ordered_adv,
            self._latest_ble_connected,
            self._ble_permission_state,
            selected_id=self._ble_selected_id,
            sort_mode=getattr(self, "_ble_sort_mode", "rssi"),
        )
        if self._view_mode == "ble":
            self._refresh_environment_panel()

    def _refresh_scan_panel(self) -> None:
        merged = _merge_current(self._cached_scan, self._latest_connection)
        if self._wifi_selected_key is not None:
            keys = set(self._wifi_ordered_keys())
            if self._wifi_selected_key not in keys:
                self._wifi_selected_key = None
        panel = self.query_one("#scan", ScanPanel)
        if not panel.display:
            return
        panel.update_scan(
            merged,
            self._latest_connection,
            self._latest_bssid,
            self._last_successful_scan_at,
            self._inv,
            self._sort_mode,
            selected_key=self._wifi_selected_key,
        )
        if self._view_mode == "wifi":
            self._refresh_environment_panel()

    def _refresh_environment_panel(self) -> None:
        """Render diagnostics for whichever view the user is currently on.

        Called from both the Wi-Fi and BLE event consumers (each one is
        gated on the view it owns) and from action_toggle_view, so the
        panel content always matches the third-slot panel below it. The
        BLE view shows vendor / category / closest summaries; the Wi-Fi
        view continues to show the existing crowding / health / roam
        score lines.
        """
        try:
            panel = self.query_one("#env", EnvironmentPanel)
        except Exception:
            return
        if self._view_mode == "ble":
            panel.update_environment_ble(
                self._latest_ble,
                self._ble_permission_state,
                self._latest_ble_connected,
            )
        elif self._view_mode == "mdns":
            panel.update_environment_mdns(self._latest_mdns)
        elif self._view_mode == "lan":
            panel.update_environment_lan(self._latest_lan)
        else:
            merged = _merge_current(
                self._cached_scan, self._latest_connection,
            )
            panel.update_environment(
                merged, self._latest_connection,
                link=self._link_diagnostic_tuple(),
                env=self._environment_diagnostic_tuple(),
            )

    def _link_diagnostic_tuple(self):
        """Return ``(gateway_agg, wan_agg, skipped_reason)`` or None.

        Decoupled from the panel so a test can poke at the same
        rendering path without spinning up a real LatencyPoller.
        """
        if not self._enable_latency or self._latency_poller is None:
            return None
        return (
            self._latency_gw_agg,
            self._latency_wan_agg,
            self._latency_poller.wan_skipped_reason,
        )

    def _environment_diagnostic_tuple(self):
        """``(label, sigma, last_event_at)`` from the EnvironmentMonitor."""
        if self._environment_monitor is None:
            return None
        return self._environment_monitor.aggregate_sigma(datetime.now().astimezone())

    def action_toggle_pause(self) -> None:
        self._paused = not self._paused
        self.sub_title = self._build_subtitle()

    def action_rescan(self) -> None:
        if self._view_mode == "lan":
            if self._lan_inventory_poller is not None:
                self._lan_inventory_poller.force_now()
                self.notify(t("Sweeping LAN…"))
            else:
                self.notify(t("LAN scanner starting…"))
            return
        if self._view_mode == "mdns":
            if self._mdns_poller is not None:
                self._mdns_poller.send_meta_query()
                self.notify(t("Querying Bonjour services…"))
            else:
                self.notify(t("Bonjour browser starting…"))
            return
        if self._view_mode == "ble":
            self._refresh_ble_panel()
            self.notify(t("Refreshing BLE list…"))
            return
        self._poller.force_rescan()
        if self._view_mode == "wifi":
            self.notify(t("Rescanning Wi-Fi…"))

    def action_cycle_sort(self) -> None:
        # The `s` key cycles a per-view sort mode. Wi-Fi flips between
        # `signal` and `ap` clustering; BLE cycles `rssi → seen → vendor → name`;
        # Bonjour flips between `service` and `by-host`; LAN is a no-op.
        if self._view_mode == "ble":
            order = ("rssi", "seen", "vendor", "name")
            cur = getattr(self, "_ble_sort_mode", "rssi")
            nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "rssi"
            self._ble_sort_mode = nxt
            self._refresh_ble_panel()
            self.notify(t("BLE sort: {mode}", mode=t(nxt)))
            return
        if self._view_mode == "mdns":
            self._bonjour_sort_mode = (
                "by-host" if self._bonjour_sort_mode == "service"
                else "service"
            )
            self._bonjour_selected_key = None
            self.sub_title = self._build_subtitle()
            self._refresh_mdns_panel()
            return
        if self._view_mode != "wifi":
            return
        self._sort_mode = "ap" if self._sort_mode == "signal" else "signal"
        self.sub_title = self._build_subtitle()
        # Rebuild the scan panel immediately so the user sees the change
        # without waiting for the next 1 Hz connection update.
        self._refresh_scan_panel()

    def action_toggle_view(self) -> None:
        """Cycle the third panel slot through Wi-Fi → BLE → mDNS → LAN → Wi-Fi.

        All four pollers keep running in the background once started;
        only the visible widget changes. The mDNS and LAN pollers are
        lazy: the first cycle into each instantiates the poller and
        starts its consumer task. Subsequent cycles reuse it.
        """
        cycle = VIEW_CYCLE
        i = cycle.index(self._view_mode) if self._view_mode in cycle else 0
        self._view_mode = cycle[(i + 1) % len(cycle)]
        # Zoom follows the view: minimize BEFORE the display flip (the
        # maximize target must never be a hidden widget), re-maximize
        # the newly active panel after.
        was_zoomed = self.screen.maximized is not None
        if was_zoomed:
            self.screen.minimize()
        scan = self.query_one("#scan", ScanPanel)
        ble = self.query_one("#ble", BLEPanel)
        mdns = self.query_one("#mdns", BonjourPanel)
        lan = self.query_one("#lan", LANPanel)
        scan.display = self._view_mode == "wifi"
        ble.display = self._view_mode == "ble"
        mdns.display = self._view_mode == "mdns"
        lan.display = self._view_mode == "lan"
        # Pre-warm Bonjour as soon as the user leaves Wi-Fi. This
        # absorbs the ~300 ms – 1 s startup cost (zeroconf import +
        # multicast-socket join) while the user is reading the BLE
        # panel, so the second `n` press (BLE → mDNS) feels instant.
        # _ensure_mdns_poller is idempotent — calling it from both
        # the BLE step and the mDNS step is safe.
        if self._view_mode in ("ble", "mdns", "lan"):
            self._ensure_mdns_poller()
        # LAN poller lazy-starts only when the user actually lands on
        # the LAN view — keeps the ICMP sweep traffic gated behind a
        # deliberate gesture.
        if self._view_mode == "lan":
            self._ensure_lan_inventory_poller()
        if self._view_mode == "wifi":
            self._refresh_scan_panel()
        elif self._view_mode == "ble":
            self._refresh_ble_panel()
        elif self._view_mode == "mdns":
            self._refresh_mdns_panel()
        else:  # lan
            self._refresh_lan_panel()
        # Diagnostics panel content has to follow the view too, even
        # on the snapshot the toggle does not trigger a poller event
        # for. Calling the dispatcher unconditionally is cheap and
        # avoids one frame of stale Wi-Fi diagnostics under BLE rows
        # (the original UX wart that motivated this whole feature).
        self._refresh_environment_panel()
        self.sub_title = self._build_subtitle()
        if was_zoomed:
            self.screen.maximize(self._active_list_panel(), container=False)
        # Refresh the footer so n's label flips to match the new view
        # and the Wi-Fi-only re-roam entry appears / disappears.
        self.query_one("#footer", GroupedFooter).refresh_layout()

    def _active_list_panel(self) -> Widget:
        """The list-view widget occupying the shared panel slot."""
        ids = {"wifi": "#scan", "ble": "#ble", "mdns": "#mdns", "lan": "#lan"}
        return self.query_one(ids.get(self._view_mode, "#scan"))

    def action_toggle_zoom(self) -> None:
        """Maximize the active list panel in place — the live widget,
        so polling updates, sort and row selection keep working — or
        restore the stacked layout when already zoomed."""
        if self.screen.maximized is not None:
            self.screen.minimize()
            return
        self.screen.maximize(self._active_list_panel(), container=False)

    def action_unzoom(self) -> None:
        """Esc restore for a zoomed panel (check_action gates this to
        'something is actually maximized')."""
        if self.screen.maximized is not None:
            self.screen.minimize()

    _DETAIL_TRACKING_MODALS = (
        WifiDetailScreen,
        BLEDetailScreen,
        BonjourDetailScreen,
        LANDetailScreen,
    )

    _DEFAULT_SCREEN_ONLY_ACTIONS = frozenset({
        "inspect_selected",
        "toggle_zoom",
        "unzoom",
        "reroam",
        "toggle_view",
        "cycle_sort",
        "rescan",
        "toggle_pause",
        "open_lan_probe_consent",
        "show_events",
        "show_help",
        "show_basics",
        "show_companion",
    })

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Scope view-dependent and default-screen bindings.

        - ``reroam`` (`c`) bounces the Wi-Fi link; it only makes sense
          (and only shows in the footer) on the Wi-Fi view.
        - ``select_prev`` / ``select_next`` (`up` / `down`, `priority=True`)
          stay active on the 4 live-tracking detail modals (so arrow keys
          step through rows in-place), but are disabled on scrollable /
          non-tracking modals (`HelpScreen`, `BasicsScreen`, `EventsScreen`,
          `CompanionScreen`, etc.) so those modals scroll normally.
        - All other default-screen actions (including `priority=True`
          `inspect_selected` on `enter`/`i`) are disabled whenever ANY modal
          is on top, preventing stacked detail modals and freeing `Enter`
          for `EventsScreen`.
        """
        if self.screen is not self.screen_stack[0]:
            if action in ("select_prev", "select_next"):
                return isinstance(self.screen, self._DETAIL_TRACKING_MODALS)
            if action in self._DEFAULT_SCREEN_ONLY_ACTIONS:
                return False
        if action == "reroam" and self._view_mode != "wifi":
            return False
        if action == "cycle_sort" and self._view_mode not in ("wifi", "ble", "mdns"):
            return False
        if action == "unzoom" and self.screen.maximized is None:
            return False
        return True

    def action_show_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_show_basics(self) -> None:
        self.push_screen(BasicsScreen())

    def _sync_short_screen_class(self) -> None:
        """Apply compact vertical caps on short terminals (< 38 rows, e.g. 80x24)
        so the main Nearby list panel never collapses to zero height."""
        try:
            height = self.size.height
            target = self.screen_stack[0] if self.screen_stack else self.screen
            target.set_class(0 < height < 38, "-short-screen")
        except Exception:
            pass

    async def _on_resize(self, event) -> None:
        # Textual's App._on_resize stops the Resize event, so a plain
        # `on_resize` handler on DitingApp never fires. Override `_on_resize`
        # so toggling across the 38-row threshold always updates `-short-screen`.
        await super()._on_resize(event)
        self._sync_short_screen_class()

    def action_show_events(self) -> None:
        """Open the modal Events browser bound to the unified ring."""
        baselines: list[APBaseline] = []
        if self._environment_monitor is not None:
            baselines = self._environment_monitor.baseline_summary()
        self.push_screen(EventsScreen(
            ring_snapshot=self._events_ring.snapshot(),
            baselines=baselines,
            sigma_history=list(self._sigma_history),
            initial_filter=self._events_filter,
        ))

    # ------------------------------------------------------------------
    # BLE row navigation + inspect
    #
    # Moving the cursor by identifier (not index) keeps the selection
    # stable across snapshots — RSSI re-sort, merge folds, devices
    # dropping off the list, all of those are common, and an
    # index-based cursor would jump to a different physical device on
    # essentially every snapshot. The ordered-id list is the order the
    # panel currently renders.
    # ------------------------------------------------------------------

    def _ble_ordered_ids(self) -> list[str]:
        """The full identifier order rendered in the BLE panel right now.

        Connected peripherals first (matching the panel layout), then
        advertising rows in the active BLE sort order.
        """
        return (
            [d.identifier for d in self._latest_ble_connected]
            + [d.identifier for d in self._ble_sorted_advertising()]
        )

    def _ble_lookup(self, ident: str) -> BLEDevice | None:
        for d in self._latest_ble_connected:
            if d.identifier == ident:
                return d
        for d in self._latest_ble:
            if d.identifier == ident:
                return d
        return None

    def _ble_set_selected(self, ident: str, *, inspect: bool = False) -> None:
        """Public hook for child widgets (BLEPanel mouse handler) to
        request a selection change. Optionally opens the detail modal
        in the same call — mouse clicks are tap-to-inspect, so the
        user doesn't have to follow the click with a keyboard 'i'.
        """
        if ident not in self._ble_ordered_ids():
            return
        self._ble_selected_id = ident
        self._refresh_ble_panel()
        if inspect:
            device = self._ble_lookup(ident)
            if device is not None:
                self.push_screen(BLEDetailScreen(
                    device=device,
                    history=self._ble_history.get(ident),
                ))

    def _step_view_selection(
        self,
        *,
        view: str,
        order: list[str],
        attr: str,
        delta: int,
        refresh,
    ) -> None:
        if self._view_mode != view or not order:
            return
        cur = getattr(self, attr)
        if cur is None or cur not in order:
            nxt = order[0]
        else:
            idx = order.index(cur)
            nxt = order[max(0, min(len(order) - 1, idx + delta))]
        setattr(self, attr, nxt)
        refresh()

    def action_ble_select_prev(self) -> None:
        self._step_view_selection(
            view="ble", order=self._ble_ordered_ids(),
            attr="_ble_selected_id", delta=-1, refresh=self._refresh_ble_panel,
        )

    def action_ble_select_next(self) -> None:
        self._step_view_selection(
            view="ble", order=self._ble_ordered_ids(),
            attr="_ble_selected_id", delta=1, refresh=self._refresh_ble_panel,
        )

    def action_ble_inspect(self) -> None:
        """Open the BLE detail modal for the selected device.

        With no explicit selection (user hasn't moved the cursor yet),
        defaults to the first row in the panel — strongest connected
        peripheral if any, otherwise the strongest advertising row.
        """
        if self._view_mode != "ble":
            return
        order = self._ble_ordered_ids()
        if not order:
            return
        ident = self._ble_selected_id if self._ble_selected_id in order else order[0]
        device = self._ble_lookup(ident)
        if device is None:
            return
        # Stash the selection so the panel highlight reflects the
        # device the modal is currently looking at, even on the first
        # press (no prior up/down).
        self._ble_selected_id = ident
        self._refresh_ble_panel()
        self.push_screen(BLEDetailScreen(
            device=device,
            history=self._ble_history.get(ident),
        ))

    # ------------------------------------------------------------------
    # Wi-Fi / Bonjour row navigation + inspect
    #
    # Same selection-by-identifier discipline as BLE: the cursor tracks
    # the BSSID (or `(ssid, channel)` fallback when redacted) for Wi-Fi
    # and the service-instance FQDN for Bonjour, NOT the row index, so
    # re-sort and churn don't yank the cursor onto a different target.
    # ------------------------------------------------------------------

    def _wifi_ordered_rows_and_keys(self) -> list[tuple[ScanResult, str]]:
        """Ordered ``(ScanResult, unique_key)`` pairs matching ``ScanPanel``."""
        merged = _merge_current(self._cached_scan, self._latest_connection)
        if self._sort_mode == "ap":
            ordered: list[ScanResult] = []
            for group in _group_by_ap(merged, self._latest_bssid, self._inv):
                ordered.extend(group.rows)
        else:
            cur = (self._latest_bssid or "").lower()
            current_rows = [r for r in merged if r.bssid and r.bssid.lower() == cur]
            other_rows = [r for r in merged if not (r.bssid and r.bssid.lower() == cur)]
            other_rows.sort(
                key=lambda r: r.rssi_dbm if r.rssi_dbm is not None else -200,
                reverse=True,
            )
            ordered = current_rows + other_rows
        return list(zip(ordered, _scan_row_keys(ordered)))

    def _wifi_ordered_keys(self) -> list[str]:
        """Order of unique selection keys for the Wi-Fi scan list."""
        return [key for _, key in self._wifi_ordered_rows_and_keys()]

    def _wifi_lookup(self, key: str) -> ScanResult | None:
        for r, row_key in self._wifi_ordered_rows_and_keys():
            if row_key == key:
                return r
        return None

    def _wifi_set_selected(self, key: str, *, inspect: bool = False) -> None:
        """Public hook for ScanPanel.on_click and the keyboard
        dispatcher — request a selection change, optionally opening
        the detail modal in the same call.
        """
        if key not in self._wifi_ordered_keys():
            return
        self._wifi_selected_key = key
        self._refresh_scan_panel()
        if inspect:
            scan = self._wifi_lookup(key)
            if scan is not None:
                self.push_screen(WifiDetailScreen(
                    scan=scan,
                    connection=self._latest_connection,
                    inv=self._inv,
                    environment_monitor=self._environment_monitor,
                    event_ring=self._events_ring,
                    latest_scan=list(self._cached_scan),
                ))

    def action_wifi_select_prev(self) -> None:
        self._step_view_selection(
            view="wifi", order=self._wifi_ordered_keys(),
            attr="_wifi_selected_key", delta=-1, refresh=self._refresh_scan_panel,
        )

    def action_wifi_select_next(self) -> None:
        self._step_view_selection(
            view="wifi", order=self._wifi_ordered_keys(),
            attr="_wifi_selected_key", delta=1, refresh=self._refresh_scan_panel,
        )

    def action_wifi_inspect(self) -> None:
        if self._view_mode != "wifi":
            return
        order = self._wifi_ordered_keys()
        if not order:
            return
        key = (
            self._wifi_selected_key
            if self._wifi_selected_key in order
            else order[0]
        )
        scan = self._wifi_lookup(key)
        if scan is None:
            return
        self._wifi_selected_key = key
        self._refresh_scan_panel()
        self.push_screen(WifiDetailScreen(
            scan=scan,
            connection=self._latest_connection,
            inv=self._inv,
            environment_monitor=self._environment_monitor,
            event_ring=self._events_ring,
            latest_scan=list(self._cached_scan),
        ))

    def _bonjour_ordered_keys(self) -> list[str]:
        if self._bonjour_sort_mode == "by-host":
            return [host for host, _ in _bonjour_group_hosts(self._latest_mdns)]
        return [_bonjour_row_key(d) for d in self._latest_mdns]

    def _bonjour_lookup(self, key: str):
        if self._bonjour_sort_mode == "by-host":
            for host, members in _bonjour_group_hosts(self._latest_mdns):
                if host == key:
                    return max(members, key=lambda d: d.last_seen)
            return None
        for d in self._latest_mdns:
            if _bonjour_row_key(d) == key:
                return d
        return None

    def _bonjour_set_selected(
        self, key: str, *, inspect: bool = False,
    ) -> None:
        if key not in self._bonjour_ordered_keys():
            return
        self._bonjour_selected_key = key
        self._refresh_mdns_panel()
        if inspect:
            device = self._bonjour_lookup(key)
            if device is not None:
                self.push_screen(BonjourDetailScreen(
                    device=device,
                    latest_mdns=list(self._latest_mdns),
                    latest_ble=list(self._latest_ble),
                    latest_connection=self._latest_connection,
                    lan_host=self._bonjour_lan_host_for(device),
                ))

    def action_bonjour_select_prev(self) -> None:
        self._step_view_selection(
            view="mdns", order=self._bonjour_ordered_keys(),
            attr="_bonjour_selected_key", delta=-1, refresh=self._refresh_mdns_panel,
        )

    def action_bonjour_select_next(self) -> None:
        self._step_view_selection(
            view="mdns", order=self._bonjour_ordered_keys(),
            attr="_bonjour_selected_key", delta=1, refresh=self._refresh_mdns_panel,
        )

    def action_bonjour_inspect(self) -> None:
        if self._view_mode != "mdns":
            return
        order = self._bonjour_ordered_keys()
        if not order:
            return
        key = (
            self._bonjour_selected_key
            if self._bonjour_selected_key in order
            else order[0]
        )
        device = self._bonjour_lookup(key)
        if device is None:
            return
        self._bonjour_selected_key = key
        self._refresh_mdns_panel()
        self.push_screen(BonjourDetailScreen(
            device=device,
            latest_mdns=list(self._latest_mdns),
            latest_ble=list(self._latest_ble),
            latest_connection=self._latest_connection,
            lan_host=self._bonjour_lan_host_for(device),
        ))

    # ------------------------------------------------------------------
    # View-dispatching select / inspect actions
    #
    # The `up` / `down` / `enter` / `i` bindings route to a single
    # action that branches on the active view. Each per-view action is
    # already view-gated (no-op when the active view doesn't match), so
    # the dispatcher just calls all three and lets the gates filter.
    # That keeps the binding table flat (one Binding per key) while
    # preserving the per-view contract pinned in the tui-shell spec.
    #
    # After advancing the selection we also sync any open detail
    # modal so arrow keys "walk" through the list with the modal
    # tracking — without the modal having to register its own
    # priority binding (which would conflict with the App-level one).
    # ------------------------------------------------------------------

    def action_select_prev(self) -> None:
        self.action_wifi_select_prev()
        self.action_ble_select_prev()
        self.action_bonjour_select_prev()
        self.action_lan_select_prev()
        self._sync_open_detail_modal()

    def action_select_next(self) -> None:
        self.action_wifi_select_next()
        self.action_ble_select_next()
        self.action_bonjour_select_next()
        self.action_lan_select_next()
        self._sync_open_detail_modal()

    def action_inspect_selected(self) -> None:
        self.action_wifi_inspect()
        self.action_ble_inspect()
        self.action_bonjour_inspect()
        self.action_lan_inspect()

    # ------------------------------------------------------------------
    # LAN row navigation + inspect
    # ------------------------------------------------------------------

    def _lan_ordered_macs(self) -> list[str]:
        if self._latest_lan is None:
            return []
        return [h.mac for h in self._latest_lan.hosts]

    def _lan_lookup(self, mac: str):
        if self._latest_lan is None:
            return None
        for h in self._latest_lan.hosts:
            if h.mac == mac:
                return h
        return None

    def _lan_host_at_ip(self, ip: str | None):
        """Return the LANHost serving ``ip``, or None when no match.

        Used by the Bonjour panel + Bonjour detail modal to
        cross-reference into the LAN side: pulls MAC / OUI vendor /
        device class / TTL / NBNS / UPnP fields that the LAN poller
        knows but mDNS doesn't carry. The symmetric direction (LAN
        side pulling Bonjour service categories) is already in
        ``_build_bonjour_index`` in ``lan.py``.

        O(N) over the latest LAN snapshot. Callers that hit this
        per-row should cache via ``_lan_index_by_ip()`` instead so
        a large LAN doesn't quadratic-scan the Bonjour panel.
        """
        if not ip or self._latest_lan is None:
            return None
        for h in self._latest_lan.hosts:
            if h.ip == ip:
                return h
        return None

    def _bonjour_lan_host_for(self, device):
        """Return the LANHost matching this Bonjour device's first
        IPv4 address, or None when no LAN row corresponds.

        Used by ``BonjourDetailScreen`` to render the new
        `LAN host` cross-reference section. Caller-side helper so
        the modal stays unaware of the App's state layout.
        """
        addresses = getattr(device, "addresses", None) or ()
        for addr in addresses:
            if ":" in addr:
                continue  # IPv4 only; the LAN inventory is v4-keyed
            host = self._lan_host_at_ip(addr)
            if host is not None:
                return host
        return None

    def _lan_index_by_ip(self):
        """Build a single ``{ip: LANHost}`` snapshot for one render
        pass. Far cheaper than calling ``_lan_host_at_ip`` once per
        Bonjour row on busy networks (40+ rows × 50+ LAN hosts =
        2000 inner-loop iterations; the dict cuts it to N+M)."""
        if self._latest_lan is None:
            return {}
        return {h.ip: h for h in self._latest_lan.hosts}

    def _active_lan_subnet(self) -> str | None:
        parts: list[str] = []
        if self._latest_lan is not None and getattr(self._latest_lan, "subnet", None):
            parts.append(self._latest_lan.subnet)
        conn = self._latest_connection
        if conn is not None:
            if conn.ip_address:
                parts.append(f"{conn.ip_address}/24")
            if conn.router_ip:
                parts.append(f"{conn.router_ip}/32" if parts else conn.router_ip)
        return ",".join(parts) if parts else None

    def _trigger_remote_lan_refresh(self) -> None:
        if self._lan_snapshot_throttle is not None:
            self._lan_snapshot_throttle.force_next()
        poller = getattr(self, "_lan_inventory_poller", None)
        if poller is not None and callable(getattr(poller, "force_now", None)):
            poller.force_now()
            return
        try:
            self.call_from_thread(self._ensure_lan_inventory_poller)
        except RuntimeError:
            try:
                self._ensure_lan_inventory_poller()
            except Exception:
                pass

    def _publish_cached_lan_snapshot(self) -> None:
        sink = self._companion_sink
        latest = self._latest_lan
        hosts = getattr(latest, "hosts", None) if latest is not None else None
        if sink is None or not hosts:
            return
        from ..companion.lan_bridge import LanSnapshotThrottle, build_lan_snapshot_payload

        if self._lan_snapshot_throttle is None:
            self._lan_snapshot_throttle = LanSnapshotThrottle()
        self._lan_snapshot_throttle.force_next()
        conn = self._latest_connection
        self._lan_snapshot_throttle.maybe_publish(
            sink,
            build_lan_snapshot_payload(
                hosts,
                subnet=getattr(latest, "subnet", None),
                gateway_ip=conn.router_ip if conn else None,
                ssid=conn.ssid if conn else None,
                familiarity=self._familiarity_store,
            ),
        )

    def _run_remote_checkup(self, cmd_id: str) -> dict[str, object]:
        from ..companion.runtime import run_remote_checkup_sync

        conn = self._latest_connection
        latest_lan = self._latest_lan
        lan_hosts = (
            list(latest_lan.hosts)
            if latest_lan is not None and getattr(latest_lan, "hosts", None)
            else None
        )
        ble_active = bool(
            getattr(self, "_ble_poller", None) is not None
            or getattr(self, "_ble_helper_path", None)
        )
        ble_snapshot = (
            list(self._latest_ble)
            + list(getattr(self, "_latest_ble_connected", ()) or ())
            if ble_active
            else (list(self._latest_ble) if self._latest_ble else None)
        )
        return run_remote_checkup_sync(
            cmd_id,
            ssid=conn.ssid if conn else None,
            scene=self._scene,
            lan_hosts=lan_hosts,
            wifi_aps=list(self._cached_scan) if self._cached_scan else None,
            ble_devices=ble_snapshot,
        )

    def _maybe_offer_tui_desktop_status(self, sink) -> None:
        if self._daemon_active or sink is None:
            return
        try:
            import socket as _socket
            from ..companion.runtime import (
                DesktopStatusThrottle,
                build_desktop_status_payload,
            )

            if self._desktop_status_throttle is None:
                self._desktop_status_throttle = DesktopStatusThrottle()
            weekly_cache = getattr(self, "_weekly_summary_cache", None)
            if weekly_cache is None:
                from ..weekly_report import WeeklySummaryCache
                weekly_cache = WeeklySummaryCache(ttl_s=60.0)
                self._weekly_summary_cache = weekly_cache
            conn = self._latest_connection
            lan_hosts = (
                getattr(self._latest_lan, "hosts", ())
                if self._latest_lan is not None
                else ()
            )
            gw_agg = self._latency_gw_agg
            wan_agg = self._latency_wan_agg
            payload = build_desktop_status_payload(
                online=True,
                link_state="associated" if conn is not None else "disassociated",
                scene=self._scene,
                lan_count=len(lan_hosts or ()),
                ble_count=len(self._latest_ble or ()),
                camera_enabled=bool(getattr(sink, "camera_enabled", False)),
                ssid=conn.ssid if conn else None,
                bssid=conn.bssid if conn else None,
                rssi_dbm=conn.rssi_dbm if conn else None,
                gateway_rtt_ms=getattr(gw_agg, "rtt_ms", None),
                wan_rtt_ms=getattr(wan_agg, "rtt_ms", None),
                wan_loss_pct=getattr(wan_agg, "loss_pct", None),
                hostname=_socket.gethostname(),
                daemon_active=False,
                recent_outages=(
                    self._outage_tracker.recent_count()
                    if getattr(self, "_outage_tracker", None) is not None
                    else 0
                ),
                weekly_summary=weekly_cache.get(),
            )
            if self._desktop_status_throttle.should_emit(payload):
                sink.offer_silent(payload)
        except Exception:
            pass

    def _lan_set_selected(self, mac: str, *, inspect: bool = False) -> None:
        if mac not in self._lan_ordered_macs():
            return
        self._lan_selected_mac = mac
        self._refresh_lan_panel()
        if inspect:
            host = self._lan_lookup(mac)
            if host is not None:
                self.push_screen(
                    LANDetailScreen(
                        host=host,
                        familiarity=self._familiarity_store,
                        allowed_subnet=self._active_lan_subnet(),
                    )
                )

    def action_lan_select_prev(self) -> None:
        self._step_view_selection(
            view="lan", order=self._lan_ordered_macs(),
            attr="_lan_selected_mac", delta=-1, refresh=self._refresh_lan_panel,
        )

    def action_lan_select_next(self) -> None:
        self._step_view_selection(
            view="lan", order=self._lan_ordered_macs(),
            attr="_lan_selected_mac", delta=1, refresh=self._refresh_lan_panel,
        )

    def action_lan_inspect(self) -> None:
        if self._view_mode != "lan":
            return
        order = self._lan_ordered_macs()
        if not order:
            return
        mac = (
            self._lan_selected_mac
            if self._lan_selected_mac in order
            else order[0]
        )
        host = self._lan_lookup(mac)
        if host is None:
            return
        self._lan_selected_mac = mac
        self._refresh_lan_panel()
        self.push_screen(
            LANDetailScreen(
                host=host,
                familiarity=self._familiarity_store,
                allowed_subnet=self._active_lan_subnet(),
            )
        )

    def action_open_lan_probe_consent(self) -> None:
        """Open the public-scene one-shot LAN probe consent modal.

        Three gates: we must be on the LAN view, the scene must be
        ``public``, and probing must currently be off (i.e. the
        scene default isn't overridden by ``DITING_LAN_PROBE=1``).
        Outside any of those, the key is a no-op — keeps muscle
        memory from accidentally bringing up the dialog where it
        wouldn't change anything.
        """
        if self._view_mode != "lan":
            return
        if self._scene != "public":
            return
        if self._lan_active_probe:
            # Active-probe is already on (scene default OR env
            # override); the modal would just be busy-work.
            return
        ssid = None
        conn = getattr(self, "_latest_connection", None)
        if conn is not None:
            ssid = getattr(conn, "ssid", None)
        self.push_screen(
            LANProbeConsentScreen(scene=self._scene, ssid=ssid),
        )

    def _consent_one_shot_lan_probe(
        self, *, scene: str, ssid: str | None,
    ) -> None:
        """Hand-off from ``LANProbeConsentScreen.action_confirm``.

        Logs the consent JSONL event, arms the poller's one-shot
        flag, and kicks an immediate sweep. The modal closes
        itself.
        """
        from ..events import LANActiveProbeConsentedEvent
        poller = self._lan_inventory_poller
        # Estimate the packets this consented sweep will send. NBNS
        # targets are silent hosts; SSDP + mDNS are 1 multicast each.
        nbns_targets = 0
        if poller is not None:
            for host in poller._state.values():
                if host.is_self:
                    continue
                if host.bonjour_name or host.hostname:
                    continue
                nbns_targets += 1
        # Emit the audit event regardless of whether the poller
        # exists — consent was given; the user's decision belongs
        # in the log even if the probe couldn't run.
        try:
            self._event_logger.emit_lan_active_probe_consented(
                LANActiveProbeConsentedEvent(
                    timestamp=datetime.now(timezone.utc),
                    scene=scene,
                    ssid=ssid,
                    nbns_packets=nbns_targets,
                    ssdp_packets=1,
                    mdns_packets=1,
                )
            )
        except Exception:
            # Logging failure must not block the probe arming.
            pass
        if poller is not None:
            poller._one_shot_probe_armed = True
            poller.force_now()
            # Bump the subtitle so the user sees the `[probing]`
            # chip immediately.
            if self._view_mode == "lan":
                self.sub_title = self._build_subtitle()

    def _sync_open_detail_modal(self, screen_type: type | None = None) -> None:
        """If a detail modal is currently on the screen stack, ask it
        to re-render against the App's latest selection. Walks the
        stack rather than peeking only at the top so future stacked
        modals don't break the contract. When ``screen_type`` is set,
        only matching modal instances are refreshed."""
        for screen in self.screen_stack:
            if screen_type is not None and not isinstance(screen, screen_type):
                continue
            sync = getattr(screen, "sync_to_app_selection", None)
            if callable(sync):
                sync()

    async def action_reroam(self) -> None:
        """Force a fresh association so the OS reselects the best BSSID.

        macOS does not roam off a 'good enough' AP (~ -75 dBm threshold,
        independent of nearby alternatives). This binding cycles the
        Wi-Fi radio off then on, which is the same path as
        click-menu-off, click-menu-on — full auto-join with Keychain
        credentials, works for both WPA personal and 802.1X Enterprise.
        Runs off the UI thread so its radio-cycle sleep never stalls TUI input.
        """
        if self._reroam_inflight:
            return
        self._reroam_inflight = True
        try:
            fn = getattr(self._backend, "force_reroam", None)
            ok = bool(await run_daemon(fn)) if callable(fn) else False
        finally:
            self._reroam_inflight = False
        if ok:
            self.notify(
                t("Wi-Fi off → on — reconnecting via auto-join (2-5 s)")
            )
        else:
            self.notify(t("no Wi-Fi interface"), severity="warning")

    def _dispatch_wifi_join(self, *, ssid: str, bssid: str | None) -> None:
        """Kick off a background `Backend.associate(ssid, bssid)` call.

        Called from `WifiDetailScreen.action_wifi_join` after the
        user confirms in `JoinConfirmScreen`. Sets the
        `(joining…)` annotation deadline 90 s out (matching the helper's
        interactive Keychain/password-sheet timeout), notifies immediately,
        and runs the blocking subprocess call on an exclusive worker thread
        so duplicate presses cannot spawn concurrent associate helpers.
        """
        if self._wifi_join_inflight:
            return
        associate = getattr(self._backend, "associate", None)
        if associate is None:
            self.notify(
                t("Join failed: {message}", message=t("no Wi-Fi interface")),
                severity="error",
            )
            return
        self._wifi_join_inflight = True
        self._app_joining_to = (
            ssid, datetime.now().astimezone() + timedelta(seconds=90),
        )
        self._sync_open_detail_modal()
        self.notify(t("Joining {ssid}…", ssid=ssid), severity="information")

        async def _run() -> None:
            try:
                result = await run_daemon(associate, ssid, bssid=bssid)
            except Exception as exc:  # defensive: helper or backend bug
                self._app_joining_to = None
                self._sync_open_detail_modal()
                self.notify(
                    t("Join failed: {message}", message=str(exc)),
                    severity="error",
                )
                return
            finally:
                self._wifi_join_inflight = False
            self._render_associate_outcome(ssid, result)

        self.run_worker(
            _run(), exclusive=True, group="wifi-join", name="wifi-join",
        )

    def _render_associate_outcome(self, ssid: str, result) -> None:
        """Translate an `AssociateResult` into one user-facing notify.

        Severity per spec: information for success, warning for
        user-cancelled (the user knows what they did, no alarm
        sound), error for everything else (auth failures, Enterprise,
        SSID gone, generic helper error).
        """
        if result.ok:
            # Success path. Hide the `(joining…)` annotation now
            # rather than waiting for the next 1 Hz poll — the
            # poller will catch up shortly and the modal would
            # otherwise show `(joining…)` next to a connection
            # state that has already settled.
            self._app_joining_to = None
            self._sync_open_detail_modal()
            if result.keychain_saved:
                self.notify(
                    t(
                        "Joined {ssid} · password saved to Keychain",
                        ssid=ssid,
                    ),
                    severity="information",
                )
            else:
                self.notify(
                    t("Joined {ssid}", ssid=ssid),
                    severity="information",
                )
            return
        # Failure path: clear the annotation immediately so the
        # modal stops claiming we're still joining.
        self._app_joining_to = None
        self._sync_open_detail_modal()
        code = result.error_code or "unknown"
        if code == "cancelled":
            self.notify(
                t("Cancelled join of {ssid}", ssid=ssid),
                severity="warning",
            )
        elif code == "auth_failed":
            self.notify(
                t("Wrong password for {ssid}", ssid=ssid),
                severity="error",
            )
        elif code == "enterprise_unsupported":
            self.notify(
                t(
                    "Cannot join {ssid}: Enterprise / 802.1X networks "
                    "must be joined from the system Wi-Fi menu first; "
                    "diting can use the saved credential afterwards.",
                    ssid=ssid,
                ),
                severity="error",
            )
        elif code == "ssid_not_found":
            self.notify(
                t("{ssid} is no longer in range", ssid=ssid),
                severity="error",
            )
        else:
            msg = result.error_message or t("(unknown)")
            self.notify(
                t("Join failed: {message}", message=msg),
                severity="error",
            )

    def _build_subtitle(self) -> str:
        # Header subtitle is for state the user can't otherwise see at
        # a glance: which view is active, that view's poll cadence,
        # paused-or-not. Sort mode used to live here too, but it is
        # already echoed in each panel's border subtitle so duplicating
        # it in the header was just clutter.
        #
        # Cadence is view-specific:
        # - wifi: WiFiPoller._scan_interval (CoreWLAN BSSID scan)
        # - ble / mdns: poller is push-driven, no meaningful interval
        # - lan: LANInventoryPoller._sweep_interval_s (ICMP sweep)
        # Showing the Wi-Fi cadence on every view is misleading — it
        # made users think LAN was sweeping at the Wi-Fi rate.
        bits = [
            t("view: {mode}", mode=_view_display_name(self._view_mode))
        ]
        if self._view_mode == "wifi":
            scan_s = int(getattr(self._poller, "_scan_interval", 0))
            if scan_s:
                bits.append(t("scan {n}s", n=scan_s))
        elif self._view_mode == "lan" and self._lan_inventory_poller is not None:
            sweep_s = int(getattr(self._lan_inventory_poller, "_sweep_interval_s", 0))
            if sweep_s:
                bits.append(t("sweep {n}s", n=sweep_s))
            # [probing] chip while a consented one-shot active-probe
            # sweep is queued or in flight. Cleared by the consumer
            # task after the resulting LANInventoryUpdate lands.
            if getattr(self._lan_inventory_poller, "_one_shot_probe_armed", False):
                bits.append(t("[probing]"))
        # Scene chip — the localised name of the active scene
        # (`home` / `office` / `public` / `audit` in EN; `家` /
        # `公司` / `公共` / `排查` in ZH). Brackets are part of the
        # format and not locale-dependent. Scene is fixed at startup
        # so this never changes mid-session, but it must re-render
        # with the subtitle to stay visible after a refresh.
        scene_name = getattr(self, "_scene", "home")
        bits.append(t("[{scene}]", scene=t(scene_name)))
        # Companion / daemon status.
        if getattr(self, "_daemon_active", False):
            bits.append(t("daemon: active"))
        elif getattr(self, "_companion_sink", None) is not None:
            from ..companion import runtime as _companion_runtime
            bits.append(_companion_runtime.subtitle_chip(self._companion_sink))
        if self._paused:
            bits.append(t("PAUSED"))
        return " · ".join(bits)


__all__ = [
    'BLEDetailScreen',
    'BLEPanel',
    'BaseListPanel',
    'BasicsScreen',
    'BonjourDetailScreen',
    'BonjourPanel',
    'BrandHeader',
    'CompanionScreen',
    'ConnectionPanel',
    'DitingApp',
    'EnvironmentPanel',
    'EventsPanel',
    'EventsScreen',
    'GroupedFooter',
    'HelpScreen',
    'JoinConfirmScreen',
    'LANDetailScreen',
    'LANPanel',
    'LANProbeConsentScreen',
    'ScanPanel',
    'VIEW_CYCLE',
    'WifiDetailScreen',
    '_APGroup',
    '_BLE_EVENT_VENDOR_MAX',
    '_BLE_VENDOR_DISPLAY',
    '_BLE_VENDOR_DISPLAY_NORM',
    '_COL_AP',
    '_COL_BAND',
    '_COL_BLE_AGO',
    '_COL_BLE_ID',
    '_COL_BLE_NAME',
    '_COL_BLE_RSSI',
    '_COL_BLE_SERVICES',
    '_COL_BLE_SIGNAL',
    '_COL_BLE_VENDOR',
    '_COL_BSSID',
    '_COL_CH',
    '_COL_LAN_AGE',
    '_COL_LAN_CHIP',
    '_COL_LAN_CLASS',
    '_COL_LAN_IP',
    '_COL_LAN_MAC',
    '_COL_LAN_NAME',
    '_COL_LAN_STAR',
    '_COL_LAN_VENDOR',
    '_COL_MDNS_AGE',
    '_COL_MDNS_HOST',
    '_COL_MDNS_NAME',
    '_COL_MDNS_SERVICES',
    '_COL_MDNS_VENDOR',
    '_COL_RSSI',
    '_COL_SEC',
    '_COL_SIGNAL',
    '_COL_SSID',
    '_COL_WIDTH',
    '_CensusFold',
    '_LOGO_MARK_ART',
    '_LogoMark',
    '_MODE_PRIORITY',
    '_NEW_CHIP_GRACE_S',
    '_NEW_CHIP_WINDOW_S',
    '_PROBE_CONSENT_COOLDOWN_S',
    '_REAL_NAME_PREFIXES',
    '_ROTATING_ID_RE',
    '_TitleStack',
    '_VENDOR_SERIAL_NAME_RE',
    '_aggregate_baselines',
    '_band_bucket',
    '_band_counts',
    '_baseline_table',
    '_basics_content',
    '_best_roam_candidate',
    '_best_same_ssid_candidate',
    '_ble_age_text',
    '_ble_categories_line',
    '_ble_closest_line',
    '_ble_connected_line',
    '_ble_connected_row_line',
    '_ble_diagnostic_lines',
    '_ble_display_label',
    '_ble_event_is_silent',
    '_ble_event_vendor_label',
    '_ble_header_line',
    '_ble_label_summary',
    '_ble_row_line',
    '_ble_section_header',
    '_ble_seen_name_label',
    '_ble_services_summary',
    '_ble_vendors_line',
    '_ble_visible_line',
    '_bonjour_age_text',
    '_bonjour_borrow_vendor',
    '_bonjour_by_host_rows',
    '_bonjour_diagnostic_lines',
    '_bonjour_group_hosts',
    '_bonjour_header_line',
    '_bonjour_row_key',
    '_bonjour_row_line',
    '_channel_hint',
    '_country_codes',
    '_current_channel_load',
    '_en_bssid_word',
    '_environment_diagnostic_line',
    '_environment_lines',
    '_environment_warnings_line',
    '_ev_ts',
    '_event_format_line',
    '_events_filter_match',
    '_events_newest_first',
    '_fit_vendor',
    '_fmt',
    '_fold_at_launch_census',
    '_format_ble_device_left_event',
    '_format_ble_device_seen_event',
    '_format_bonjour_service_left_event',
    '_format_bonjour_service_seen_event',
    '_format_census_summary',
    '_format_duration_short',
    '_format_insight_event',
    '_format_lan_host_dhcp_rotation_event',
    '_format_lan_host_left_event',
    '_format_lan_host_seen_event',
    '_format_latency_spike_event',
    '_format_link_state_event',
    '_format_loss_burst_event',
    '_format_presence_line',
    '_format_reachable',
    '_format_reason_clause',
    '_format_rf_stir_event',
    '_format_roam_event',
    '_free_space_distance_m',
    '_group_by_ap',
    '_group_consecutive_ble_seen',
    '_group_header',
    '_header_line',
    '_health_line',
    '_help_content',
    '_hex_dump',
    '_import_bonjour_poller',
    '_is_enterprise',
    '_kv_line',
    '_lan_age_text',
    '_lan_diagnostic_lines',
    '_lan_header_line',
    '_lan_row_line',
    '_link_diagnostic_line',
    '_link_score',
    '_link_target_text',
    '_looks_like_rotating_id',
    '_merge_current',
    '_mode_label',
    '_norm_vendor_key',
    '_normalize_bonjour_host',
    '_presence_age_text',
    '_recommendations_line',
    '_recommended_channel',
    '_roam_event_ssid_segment',
    '_rssi_color',
    '_rssi_sparkline',
    '_rssi_text',
    '_scan_line',
    '_scan_row_key',
    '_score_line',
    '_score_style',
    '_security_badge',
    '_short_vendor',
    '_sigma_sparkline',
    '_signal_bar',
    '_strip_service_suffix',
    '_tx_max_row_value',
    '_view_display_name',
    '_view_tabs_border_title',
    '_visible_networks_line',
]
