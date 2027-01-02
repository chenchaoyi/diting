"""Headless capture engine.

`CaptureEngine` assembles and drives diting's sensors — Wi-Fi, latency,
RF/environment, BLE, LAN, mDNS/Bonjour — below the UI, emitting the same
canonical event-log JSONL the TUI writes via `EventLogger`. It exists so a
headless `diting stream` (and, later, managed capture sessions) sees
everything the dashboard sees instead of Wi-Fi only.

Every poller self-diffs internally and exposes `drain_transitions()`; the
engine's consumers are thin — iterate `events()`, drain, route each
transition to the matching `EventLogger.emit_*`. There is deliberately no
Textual / widget coupling here (the engine is the headless half of what
`DitingApp` does in `on_mount`).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
import time
from datetime import datetime, timezone

from .environment import EnvironmentMonitor, load_calibration
from .event_log import EventLogger, build_monitors_manifest
from .events import (
    BLEDeviceLeftEvent,
    BLEDeviceSeenEvent,
    BonjourServiceLeftEvent,
    BonjourServiceSeenEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LossBurstEvent,
    NetworkChangeEvent,
)
from .i18n import t
from .insights import InsightEngine, format_insight_summary
from .latency import LatencyPoller, detect_latency_spike, detect_loss_burst
from .network import lookup_ap_vendor
from .poller import ConnectionUpdate, RoamEvent, ScanUpdate, WiFiPoller
from .threats import ThreatEngine

# The full sensor vocabulary `--sensors` accepts (plus `all`). `wifi` is
# implied whenever `latency` or `rf` is requested (both derive from the
# Wi-Fi stream).
ALL_SENSORS = ("wifi", "latency", "rf", "ble", "lan", "mdns")


class CaptureEngine:
    """Drive the selected sensors and emit canonical JSONL via `logger`.

    Construct with the resolved sensor set and the scene-derived gate /
    probe values, then `await run(duration_s=...)`. `run` returns when the
    bounded window elapses; an unbounded run blocks until the task is
    cancelled (Ctrl+C / SIGTERM). Teardown (stop pollers, flush stores,
    close the logger) always runs.
    """

    def __init__(
        self,
        backend,
        inv,
        *,
        logger: EventLogger,
        sensors,
        scene_source: str = "default",
        ble_helper_path: str | None = None,
        ble_presence_gate_s: float = 5.0,
        lan_active_probe: bool = False,
        lan_upnp_fetch: bool = True,
        scan_interval: float = 7.0,
        gateway_override: str | None = None,
        wan_override: str | None = None,
        notify: bool = False,
        insight_interval_s: float = 20.0,
        familiarity_flush_interval_s: float = 60.0,
        on_status_change=None,
        close_companion_on_teardown: bool = True,
        is_daemon: bool = False,
    ) -> None:
        self._backend = backend
        self._inv = inv
        self._logger = logger
        self._sensors = set(sensors)
        self._scene_source = scene_source
        self._ble_helper_path = ble_helper_path or None
        self._ble_presence_gate_s = ble_presence_gate_s
        self._lan_active_probe = lan_active_probe
        self._lan_upnp_fetch = lan_upnp_fetch
        self._scan_interval = scan_interval
        self._gateway_override = gateway_override
        self._wan_override = wan_override
        self._notify_enabled = notify
        self._insight_interval_s = insight_interval_s
        self._familiarity_flush_interval_s = familiarity_flush_interval_s
        self._on_status_change = on_status_change
        self._close_companion_on_teardown = close_companion_on_teardown
        self._is_daemon = bool(is_daemon)
        self._notify_prefs = None
        self._prepared = False

        self._active = self._resolve_active()
        self._rf_active = self._active["rf"]
        self._mdns_active = self._active["mdns"]

        self._latest_connection = None
        self._monitor: EnvironmentMonitor | None = None
        self._bonjour = None
        self._lan = None
        self._ble_poller = None
        self._familiarity = None
        self._insight_engine: InsightEngine | None = None
        self._threat_engine: ThreatEngine | None = None
        self._latest_ble: list = []
        self._latest_lan_hosts: list = []
        self._latest_lan_subnet: str | None = None
        self._latest_visible_bssid_count: int = 0
        self._last_scene_net_sig: tuple[str | None, str | None, str | None] | None = None
        self._latest_gw_rtt_ms: float | None = None
        self._latest_wan_rtt_ms: float | None = None
        self._latest_wan_loss_pct: float | None = None
        self._outage_tracker = None
        self._companion_sink = None
        self._companion_runtime = None
        self._companion_channel: str | None = None
        self._lan_snapshot_throttle = None
        self._flush_task: asyncio.Task | None = None
        self._command_poll_task: asyncio.Task | None = None
        self._insight_task: asyncio.Task | None = None
        self._familiarity_flush_task: asyncio.Task | None = None
        self._tasks: list[asyncio.Task] = []
        self._last_event_at: dict[tuple[str, str], float] = {}

        # Watchdog (notify) state — mirrors `_run_monitor`'s prior wiring.
        if notify:
            from ._watchdog import SilenceClock, WatchdogConfig
            from .notify_prefs import NotificationPrefsStore
            self._watchdog_cfg = WatchdogConfig.from_env()
            self._silence_clock = SilenceClock(self._watchdog_cfg.silence_window_s)
            self._notify_prefs = NotificationPrefsStore()
        else:
            self._watchdog_cfg = None
            self._silence_clock = None

    # ---------- sensor resolution ----------

    def _resolve_active(self) -> dict[str, bool]:
        s = self._sensors
        wifi = ("wifi" in s) or ("latency" in s) or ("rf" in s)
        return {
            "wifi": wifi,
            "latency": "latency" in s,
            "rf": "rf" in s,
            # BLE needs a helper bundle with the ble-scan subcommand. The
            # caller resolves the path; absent means BLE can't start.
            "ble": ("ble" in s) and bool(self._ble_helper_path),
            "lan": "lan" in s,
            "mdns": "mdns" in s,
        }

    def active_sensors(self) -> dict[str, bool]:
        """The sensors that will actually run (post availability checks)."""
        return dict(self._active)

    def _active_lan_subnet(self) -> str | None:
        parts: list[str] = []
        if self._latest_lan_subnet:
            parts.append(self._latest_lan_subnet)
        conn = self._latest_connection
        if conn is not None:
            if conn.ip_address:
                parts.append(f"{conn.ip_address}/24")
            if conn.router_ip:
                parts.append(f"{conn.router_ip}/32" if parts else conn.router_ip)
        return ",".join(parts) if parts else None

    def _trigger_lan_refresh(self) -> None:
        if self._lan_snapshot_throttle is not None:
            self._lan_snapshot_throttle.force_next()
        if self._lan is not None and callable(getattr(self._lan, "force_now", None)):
            self._lan.force_now()

    def _publish_cached_lan_snapshot(self) -> None:
        sink = self._companion_sink
        if sink is None or not self._latest_lan_hosts:
            return
        from .companion.lan_bridge import LanSnapshotThrottle, build_lan_snapshot_payload

        if self._lan_snapshot_throttle is None:
            self._lan_snapshot_throttle = LanSnapshotThrottle()
        self._lan_snapshot_throttle.force_next()
        conn = self._latest_connection
        self._lan_snapshot_throttle.maybe_publish(
            sink,
            build_lan_snapshot_payload(
                self._latest_lan_hosts,
                subnet=self._latest_lan_subnet,
                gateway_ip=conn.router_ip if conn else None,
                ssid=conn.ssid if conn else None,
                familiarity=self._familiarity,
            ),
        )

    def _run_remote_checkup(self, cmd_id: str) -> dict[str, object]:
        from . import scene as _scene_mod
        from .companion.runtime import run_remote_checkup_sync

        conn = self._latest_connection
        return run_remote_checkup_sync(
            cmd_id,
            ssid=conn.ssid if conn else None,
            scene=_scene_mod.get_scene(),
            lan_hosts=list(self._latest_lan_hosts) if self._latest_lan_hosts else None,
            ble_devices=(
                list(self._latest_ble) if self._active.get("ble") else None
            ),
        )

    def _maybe_refresh_dynamic_scene(self, *, same_network: bool = False) -> bool:
        """Re-evaluate unpinned (`scene_source not in ('cli', 'env')`) scene
        whenever Wi-Fi identity/security changes or neighborhood scan settles."""
        from . import lan_probes as _lan_probes
        from . import scene as _scene_mod
        from .cli import args as _cli_args

        if self._scene_source in (_scene_mod.SOURCE_CLI, _scene_mod.SOURCE_ENV):
            return False
        conn = self._latest_connection
        if conn is None:
            return False
        resolved = _cli_args._resolve_dynamic_scene_for_connection(
            conn,
            visible_bssid_count=self._latest_visible_bssid_count,
            current_scene=_scene_mod.get_scene(),
            same_network=same_network,
        )
        if resolved is None:
            return False
        new_scene, new_source = resolved
        old_scene = _scene_mod.get_scene()
        self._scene_source = new_source
        if new_scene == old_scene:
            return False
        _scene_mod.set_scene(new_scene)
        defaults = _scene_mod.scene_defaults(new_scene)
        if not (os.environ.get("DITING_BLE_PRESENCE_GATE") or "").strip():
            new_gate = float(defaults.get("ble_presence_gate_s", 5.0))
            self._ble_presence_gate_s = new_gate
            if self._ble_poller is not None and hasattr(self._ble_poller, "_presence_gate_s"):
                self._ble_poller._presence_gate_s = new_gate
        if not (os.environ.get("DITING_LAN_PROBE") or "").strip():
            new_probe = _lan_probes.resolve_lan_active_probe(
                scene_default=bool(defaults.get("lan_active_probe", True)),
            )
            self._lan_active_probe = new_probe
            if self._lan is not None and hasattr(self._lan, "_active_probe_enabled"):
                self._lan._active_probe_enabled = new_probe
        self._notify_status_change()
        return True

    def snapshot_status(self) -> dict[str, object]:
        """Return a JSON-serializable live status snapshot for ``daemon-status.json``."""
        from . import scene as _scene_mod

        conn = self._latest_connection
        sink = self._companion_sink
        paired = bool(sink is not None and not sink.is_unpaired())
        outages = (
            self._outage_tracker.recent_count()
            if self._outage_tracker is not None
            else 0
        )
        return {
            "scene": _scene_mod.get_scene(),
            "link_state": "associated" if conn is not None else "disassociated",
            "ssid": conn.ssid if conn else None,
            "bssid": conn.bssid if conn else None,
            "rssi_dbm": conn.rssi_dbm if conn else None,
            "gateway_ip": conn.router_ip if conn else None,
            "gateway_rtt_ms": (
                round(self._latest_gw_rtt_ms, 2)
                if self._latest_gw_rtt_ms is not None
                else None
            ),
            "wan_rtt_ms": (
                round(self._latest_wan_rtt_ms, 2)
                if self._latest_wan_rtt_ms is not None
                else None
            ),
            "wan_loss_pct": (
                round(self._latest_wan_loss_pct, 1)
                if self._latest_wan_loss_pct is not None
                else None
            ),
            "lan_count": len(self._latest_lan_hosts),
            "ble_count": len(self._latest_ble),
            "recent_outages": outages,
            "companion_paired": paired,
            "camera_enabled": bool(sink.camera_enabled) if paired and sink else False,
            "sensors": dict(self._active),
        }

    def snapshot_inventory(self) -> dict[str, object]:
        """Return a JSON-serializable live LAN + BLE inventory snapshot for
        ``daemon-inventory.json`` (consumed by ``diting checkup``, ``diting devices``,
        and active-subnet home familiarity scoping)."""
        from . import familiarity as _familiarity
        from . import scene as _scene_mod

        conn = self._latest_connection
        fam = self._familiarity
        subnet = self._latest_lan_subnet
        if not subnet and conn is not None and conn.ip_address:
            subnet = f"{conn.ip_address}/24"

        lan_items: list[dict[str, object]] = []
        for h in list(self._latest_lan_hosts):
            key = _familiarity.familiarity_key("lan", mac=h.mac) if h.mac else None
            trust = fam.trust_state_for(key) if (fam is not None and key) else "unconfirmed"
            alias = fam.alias_for(key) if (fam is not None and key) else None
            lan_items.append(
                {
                    "mac": h.mac,
                    "ip": h.ip,
                    "vendor": h.vendor,
                    "vendor_raw": h.vendor_raw,
                    "hostname": h.hostname,
                    "bonjour_name": h.bonjour_name,
                    "bonjour_services": list(h.bonjour_services or ()),
                    "first_seen": h.first_seen.isoformat(),
                    "last_seen": h.last_seen.isoformat(),
                    "is_gateway": bool(h.is_gateway),
                    "is_self": bool(h.is_self),
                    "is_randomised_mac": bool(h.is_randomised_mac),
                    "last_rtt_ms": h.last_rtt_ms,
                    "last_reachable_at": (
                        h.last_reachable_at.isoformat()
                        if h.last_reachable_at is not None
                        else None
                    ),
                    "nbns_name": h.nbns_name,
                    "upnp_server": h.upnp_server,
                    "upnp_friendly_name": h.upnp_friendly_name,
                    "upnp_model": h.upnp_model,
                    "ttl": h.ttl,
                    "ttl_class": h.ttl_class,
                    "device_class": h.device_class,
                    "bonjour_model": h.bonjour_model,
                    "trust_state": "confirmed" if (h.is_self or h.is_gateway) else trust,
                    "alias": alias,
                }
            )

        ble_items: list[dict[str, object]] = []
        for d in list(self._latest_ble):
            ble_items.append(
                {
                    "identifier": d.identifier,
                    "name": d.name,
                    "vendor": d.vendor,
                    "vendor_id": d.vendor_id,
                    "services": list(d.services or ()),
                    "rssi_dbm": d.rssi_dbm,
                    "is_connectable": bool(d.is_connectable),
                    "first_seen": d.first_seen.isoformat(),
                    "last_seen": d.last_seen.isoformat(),
                    "ad_count": int(d.ad_count),
                    "merged_count": int(d.merged_count),
                    "type": d.type,
                    "device_class": d.device_class,
                    "is_connected": bool(d.is_connected),
                    "rssi_smooth": d.rssi_smooth,
                    "manufacturer_hex": d.manufacturer_hex,
                    "service_data": [
                        [str(u), str(hx)] for u, hx in (d.service_data or ())
                    ],
                }
            )

        return {
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
            "scene": _scene_mod.get_scene(),
            "ssid": conn.ssid if conn else None,
            "bssid": conn.bssid if conn else None,
            "gateway_ip": conn.router_ip if conn else None,
            "iface_ip": conn.ip_address if conn else None,
            "subnet": subnet,
            "lan_hosts": lan_items,
            "ble_devices": ble_items,
        }

    def _note(self, message: str) -> None:
        # Status / degradation notes go to stderr so stdout stays pure JSONL.
        print(f"diting: {message}", file=sys.stderr)

    def _notify_status_change(self) -> None:
        cb = self._on_status_change
        if callable(cb):
            try:
                cb()
            except Exception:  # noqa: BLE001
                pass

    # ---------- lifecycle ----------

    def prepare(self) -> None:
        """Idempotently initialize sensors, initial Wi-Fi connection, and
        companion sink so callers (such as ``diting daemon``) can publish an
        accurate initial ``daemon-status.json`` before entering ``run()``."""
        if self._prepared:
            return
        self._setup()
        self._prepared = True

    async def run(self, duration_s: float | None = None) -> None:
        try:
            self.prepare()
            self._spawn_consumers()
            if duration_s is not None:
                # Yield once so spawned consumer loops enter and arm their
                # initial timers before the bounded duration timer starts.
                await asyncio.sleep(0)
                await asyncio.sleep(duration_s)
            else:
                # Run until cancelled. Consumers self-isolate runtime errors,
                # so this gather only returns on cancellation.
                if self._tasks:
                    await asyncio.gather(*self._tasks)
                else:
                    # No sensors selected at all — nothing to do; idle until
                    # cancelled rather than exiting immediately.
                    await asyncio.Event().wait()
        finally:
            await self._teardown()

    def _setup(self) -> None:
        from . import scene as _scene_mod
        from . import familiarity as _familiarity

        if self._rf_active:
            self._monitor = EnvironmentMonitor(
                inventory=self._inv, calibration=load_calibration(),
            )

        # Yield companion sequence/command polling and OutageStore writing when
        # an external `diting daemon` is already active so standalone `diting stream`
        # or `diting capture` never collides on `seq` or steals mobile commands.
        external_daemon_active = False
        if not self._is_daemon:
            try:
                from .daemon import is_daemon_running

                external_daemon_active, _ = is_daemon_running(exclude_self=True)
            except Exception:
                external_daemon_active = False

        # Companion forwarding (opt-in via `diting companion pair`).
        if not external_daemon_active:
            try:
                from .companion import runtime as _companion_runtime
                self._companion_runtime = _companion_runtime
                self._companion_sink = _companion_runtime.build_sink()
            except Exception:
                self._companion_sink = None
        if self._companion_sink is not None:
            self._companion_channel = (
                getattr(self._companion_sink, "channel", None)
                or getattr(getattr(self._companion_sink, "client", None), "channel", None)
            )
            self._logger.set_observer(self._companion_sink.offer)

        # Familiarity / baseline store — classifies seen events.
        try:
            self._familiarity = _familiarity.FamiliarityStore(
                _familiarity.default_store_path(),
            )
            self._logger.set_familiarity_store(self._familiarity)
        except Exception:
            self._familiarity = None

        # Live insight + threat + outage engines.
        self._insight_engine = InsightEngine()
        self._logger.add_observer(self._insight_engine.observe)
        self._threat_engine = ThreatEngine(
            familiarity=self._familiarity,
            follows_min_locations=3,
        )
        self._logger.add_observer(self._threat_engine.observe)
        if not external_daemon_active:
            from .outage_log import OutageStore, OutageTracker
            self._outage_tracker = OutageTracker(OutageStore())

        # `ble` requested but unavailable → tell the user once.
        if ("ble" in self._sensors) and not self._active["ble"]:
            self._note(t(
                "BLE sensor requested but no helper with ble-scan is "
                "available; continuing without BLE",
            ))

        # Synchronously fetch the connection once so session_meta carries
        # the at-launch SSID + gateway rather than null.
        try:
            startup_conn = self._backend.get_connection()
        except Exception:
            startup_conn = None
        try:
            perm = self._backend.permission_state()
        except Exception:
            perm = None
        if startup_conn is not None:
            self._latest_connection = startup_conn

        a = self._active
        perms: dict[str, str] = {}
        if perm is not None:
            perms["location"] = perm
        if a["ble"]:
            from . import permission as _perm_mod
            bt_perm = _perm_mod.probe_bluetooth_readonly(self._ble_helper_path)
            if bt_perm is not None:
                perms["bluetooth"] = bt_perm
        self._logger.emit_session_meta(
            scene=_scene_mod.get_scene(),
            scene_source=self._scene_source,
            ssid=startup_conn.ssid if startup_conn else None,
            gateway_ip=startup_conn.router_ip if startup_conn else None,
            # The manifest reflects what the engine ACTUALLY wired — no
            # more hard-coded ble=false / lan=false.
            monitors=build_monitors_manifest(
                wifi=a["wifi"],
                scan_interval_s=self._scan_interval if a["wifi"] else None,
                ble=a["ble"],
                ble_gate_s=self._ble_presence_gate_s if a["ble"] else None,
                lan=a["lan"],
                latency=a["latency"],
                rf_stir=a["rf"],
            ),
            permissions=perms or None,
        )

        # Bonjour MUST be constructed before LAN and shared into it, so LAN
        # keeps its Bonjour-name enrichment (the TUI invariant).
        if a["mdns"] or a["lan"]:
            try:
                from .mdns import BonjourPoller
                self._bonjour = BonjourPoller()
            except Exception as exc:  # noqa: BLE001 — degrade, don't crash
                self._note(t(
                    "mDNS/Bonjour unavailable: {err}", err=str(exc),
                ))
                self._bonjour = None

    def _spawn_consumers(self) -> None:
        a = self._active
        if a["wifi"]:
            self._tasks.append(asyncio.create_task(
                self._wifi_consumer(), name="cap-wifi",
            ))
        if a["latency"]:
            self._tasks.append(asyncio.create_task(
                self._latency_consumer(), name="cap-latency",
            ))
        if a["ble"]:
            self._tasks.append(asyncio.create_task(
                self._ble_consumer(), name="cap-ble",
            ))
        # Drive Bonjour whenever it was constructed (LAN enrichment needs its
        # events() pumped even when mDNS events aren't being emitted).
        if self._bonjour is not None:
            self._tasks.append(asyncio.create_task(
                self._bonjour_consumer(), name="cap-mdns",
            ))
        if a["lan"]:
            self._tasks.append(asyncio.create_task(
                self._lan_consumer(), name="cap-lan",
            ))
        if self._insight_engine is not None or self._threat_engine is not None:
            self._insight_task = asyncio.create_task(
                self._insight_loop(), name="cap-insights",
            )
        if self._familiarity is not None:
            self._familiarity_flush_task = asyncio.create_task(
                self._familiarity_flush_loop(), name="cap-familiarity-flush",
            )
        if self._companion_sink is not None and self._companion_runtime is not None:
            self._start_companion_tasks()

    def _start_companion_tasks(self) -> None:
        if self._companion_sink is None or self._companion_runtime is None:
            return
        if self._familiarity is not None:
            self._companion_sink.set_familiarity(self._familiarity)
        self._flush_task = asyncio.create_task(
            self._companion_runtime.flush_loop(self._companion_sink),
            name="cap-companion-flush",
        )
        # Remote-camera & mobile v4 control/feedback command loop.
        on_feedback = self._companion_runtime.make_feedback_handler(
            self._familiarity,
            sink=self._companion_sink,
            active_subnet_provider=self._active_lan_subnet,
            on_lan_refresh=self._trigger_lan_refresh,
            on_lan_dirty=self._publish_cached_lan_snapshot,
            on_checkup_run=self._run_remote_checkup,
        )
        self._command_poll_task = asyncio.create_task(
            self._companion_runtime.command_poll_loop(
                self._companion_sink,
                on_feedback=on_feedback,
            ),
            name="cap-companion-cmdpoll",
        )

    async def reconcile_companion(self) -> bool:
        """Hot-reload ``CompanionSink`` when ``diting-companion.json`` is
        created, rotated to a new channel, or removed while the daemon runs.

        Returns ``True`` iff the active sink changed (paired, re-paired, or unpaired).
        """
        if os.environ.get("DITING_COMPANION") == "0":
            return False
        if self._companion_runtime is None:
            try:
                from .companion import runtime as _companion_runtime
                self._companion_runtime = _companion_runtime
            except Exception:
                return False
        rt = self._companion_runtime
        path = rt._state_path_if_paired(None)
        desired_channel: str | None = None
        if path is not None:
            try:
                from .companion.state import load_state

                st = load_state(path)
                desired_channel = st.channel if st is not None else None
            except Exception:
                desired_channel = None

        cur_sink = self._companion_sink
        cur_revoked = bool(cur_sink is not None and rt._sink_unpaired(cur_sink))
        cur_channel = None if cur_sink is None or cur_revoked else self._companion_channel

        if desired_channel == cur_channel and not cur_revoked:
            return False

        # Tear down stale companion tasks + sink with strict bounds so a
        # half-open TLS socket can never deadlock status publishing or
        # starve `CameraSessionDriver` command polling.
        for attr in ("_flush_task", "_command_poll_task"):
            task = getattr(self, attr, None)
            setattr(self, attr, None)
            if task is not None:
                task.cancel()
                try:
                    await asyncio.wait_for(task, timeout=2.0)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
        if cur_sink is not None:
            close_fn = getattr(cur_sink, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

        self._companion_sink = None
        self._companion_channel = None
        if desired_channel is not None:
            try:
                self._companion_sink = rt.build_sink(path)
            except Exception:
                self._companion_sink = None
        if self._companion_sink is not None:
            self._companion_channel = (
                getattr(self._companion_sink, "channel", None)
                or getattr(getattr(self._companion_sink, "client", None), "channel", None)
                or desired_channel
            )
            self._logger.set_observer(self._companion_sink.offer)
            self._start_companion_tasks()
            self._publish_cached_lan_snapshot()
        else:
            self._logger.set_observer(None)
        return True

    async def _insight_loop(self) -> None:
        while True:
            await asyncio.sleep(self._insight_interval_s)
            now = datetime.now(timezone.utc)
            insights = []
            if self._insight_engine is not None:
                insights.extend(self._insight_engine.collect(now))
            if self._threat_engine is not None:
                insights.extend(self._threat_engine.collect(now))
            for ev in insights:
                self._logger.emit_insight(ev)
                summary = format_insight_summary(ev.code, ev.detail)
                await self._notify(
                    {
                        "type": "insight",
                        "code": ev.code,
                        "severity": ev.severity,
                        "summary": summary,
                    },
                    target=ev.code,
                )

    async def _familiarity_flush_loop(self) -> None:
        while True:
            await asyncio.sleep(self._familiarity_flush_interval_s)
            store = self._familiarity
            if store is None:
                return
            try:
                await asyncio.to_thread(store.flush)
            except Exception:  # noqa: BLE001 — persistence must not break capture
                pass

    async def _teardown(self) -> None:
        # Cancel sensor consumers and command_poll_task BEFORE flush_task so
        # any active remote-camera `driver.stop("daemon shutdown")` audit event
        # is enqueued while the companion sink is still open.
        first_wave = [
            *self._tasks,
            self._command_poll_task,
            self._insight_task,
            self._familiarity_flush_task,
        ]
        for task in first_wave:
            if task is not None:
                task.cancel()
        for task in first_wave:
            if task is None:
                continue
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._flush_task is not None:
            self._flush_task.cancel()
            try:
                await asyncio.wait_for(self._flush_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._close_companion_on_teardown and self._companion_sink is not None:
            try:
                if not self._companion_sink.is_unpaired():
                    self._companion_sink.flush(deadline_s=1.0)
            except Exception:  # noqa: BLE001
                pass
            close = getattr(self._companion_sink, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass
        for poller in (self._bonjour, self._lan):
            if poller is not None:
                try:
                    poller.stop()
                except Exception:  # noqa: BLE001
                    pass
        if self._familiarity is not None:
            try:
                self._familiarity.flush()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._logger.close()
        except Exception:  # noqa: BLE001
            pass

    # ---------- notify / throttle helpers ----------

    async def _notify(self, payload: dict, target: str) -> None:
        if not self._notify_enabled:
            return
        from . import scene as _scene_mod
        from ._watchdog import maybe_notify
        await maybe_notify(
            payload,
            target=target,
            clock=self._silence_clock,
            config=self._watchdog_cfg,
            prefs=self._notify_prefs,
            familiarity=self._familiarity,
            scene=_scene_mod.get_scene(),
            explicit_opt_in=not self._is_daemon,
        )

    def _should_fire(self, kind: str, target: str, cooldown_s: float = 30.0) -> bool:
        now = time.monotonic()
        last = self._last_event_at.get((kind, target))
        if last is not None and (now - last) < cooldown_s:
            return False
        self._last_event_at[(kind, target)] = now
        return True

    def _fire_network_change(
        self,
        *,
        previous_router_ip: str | None,
        new_router_ip: str | None,
        previous_ssid: str | None = None,
        previous_bssid: str | None = None,
    ) -> None:
        new_ssid = self._latest_connection.ssid if self._latest_connection else None
        new_bssid = self._latest_connection.bssid if self._latest_connection else None
        ev = NetworkChangeEvent(
            timestamp=datetime.now().astimezone(),
            previous_router_ip=previous_router_ip,
            new_router_ip=new_router_ip,
            previous_ssid=previous_ssid,
            new_ssid=new_ssid,
            previous_bssid=previous_bssid,
            new_bssid=new_bssid,
        )
        self._logger.emit_network_change(ev)
        if self._outage_tracker is not None:
            self._outage_tracker.observe_network_change(
                ts=ev.timestamp,
                ssid=new_ssid,
                gateway_ip=new_router_ip,
            )
        if self._bonjour is not None:
            self._bonjour.reset_network()
        self._latest_visible_bssid_count = 0
        self._maybe_refresh_dynamic_scene(same_network=False)
        # Re-record currently-active BLE devices in the new location epoch so
        # continuously carried trackers trigger `follows_you` in headless
        # `stream`/`capture` sessions just like the TUI.
        if self._threat_engine is not None and self._latest_ble:
            from .ble import service_data_identity
            from .familiarity import familiarity_key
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
                sid = self._logger._stable_id(fkey)
                p: dict[str, object] = {
                    "identifier": d.identifier,
                    "device_type": d.type,
                    "name": d.name,
                    "vendor": d.vendor,
                }
                if sid:
                    p["stable_id"] = sid
                if self._familiarity is not None and fkey:
                    p["familiarity"] = self._familiarity.classify(fkey)
                active_payloads.append(p)
            self._threat_engine.observe_active_ble(active_payloads)
        # Reset event-throttle bookkeeping so the first incident on the new
        # network fires immediately rather than being suppressed by a
        # cooldown left over from the old network.
        self._last_event_at.clear()

    # ---------- consumers ----------

    async def _wifi_consumer(self) -> None:
        sampling_channel: dict[str, int | None] = {"value": None}
        backoff_s = 1.0
        while True:
            poller = WiFiPoller(self._backend, scan_interval=self._scan_interval)
            try:
                async with contextlib.aclosing(poller.events()) as stream:
                    async for event in stream:
                        backoff_s = 1.0
                        try:
                            now = datetime.now(timezone.utc)
                            if isinstance(event, ConnectionUpdate):
                                prev_conn = self._latest_connection
                                conn = event.connection
                                self._latest_connection = conn
                                prev_sig = (
                                    prev_conn is not None,
                                    prev_conn.ssid if prev_conn else None,
                                    prev_conn.bssid if prev_conn else None,
                                )
                                new_sig = (
                                    conn is not None,
                                    conn.ssid if conn else None,
                                    conn.bssid if conn else None,
                                )
                                scene_changed = False
                                if conn is not None:
                                    net_sig = (conn.ssid, conn.security, conn.router_ip)
                                    if net_sig != self._last_scene_net_sig:
                                        if self._last_scene_net_sig is not None and conn.ssid != self._last_scene_net_sig[0]:
                                            self._latest_visible_bssid_count = 0
                                        self._last_scene_net_sig = net_sig
                                        scene_changed = self._maybe_refresh_dynamic_scene(
                                            same_network=False,
                                        )
                                if (
                                    new_sig != prev_sig
                                    or (prev_conn is None and conn is not None)
                                ) and not scene_changed:
                                    self._notify_status_change()
                                if self._outage_tracker is not None:
                                    self._outage_tracker.observe_link_state(
                                        state="associated" if conn is not None else "disassociated",
                                        ts=now,
                                        ssid=conn.ssid if conn else None,
                                        gateway_ip=conn.router_ip if conn else None,
                                    )
                                    if conn is not None and not conn.router_ip:
                                        self._outage_tracker.observe_network_change(
                                            ts=now,
                                            ssid=conn.ssid,
                                            gateway_ip=None,
                                        )
                                self._logger.emit_connection_update(
                                    conn, now=now,
                                    vendor=lookup_ap_vendor(conn.bssid if conn else None),
                                )
                                sampling_channel["value"] = conn.channel if conn else None
                                self._logger.emit_link_sample(conn, now=now)
                                if conn is None:
                                    continue
                                if (
                                    self._monitor is not None
                                    and conn.bssid is not None
                                    and conn.rssi_dbm is not None
                                ):
                                    self._monitor.ingest(
                                        conn.bssid, conn.rssi_dbm, now, ssid=conn.ssid,
                                    )
                                    for stir in self._monitor.fire_events(now):
                                        self._logger.emit_rf_stir(stir)
                                        await self._notify(
                                            {"type": "rf_stir", "confidence": stir.confidence,
                                             "location": stir.location,
                                             "magnitude_db": stir.magnitude_db},
                                            target=stir.location,
                                        )
                            elif isinstance(event, ScanUpdate):
                                self._latest_visible_bssid_count = len(event.results)
                                self._maybe_refresh_dynamic_scene(same_network=True)
                                if self._monitor is not None:
                                    for r in event.results:
                                        if r.bssid is not None and r.rssi_dbm is not None:
                                            self._monitor.ingest(
                                                r.bssid, r.rssi_dbm, now, ssid=r.ssid,
                                            )
                                from .tui.scoring import _current_channel_load
                                ch = sampling_channel["value"]
                                self._logger.emit_scan_summary(
                                    neighbor_count=len(event.results),
                                    co_channel_count=_current_channel_load(
                                        event.results, self._latest_connection,
                                    ),
                                    current_channel=ch,
                                    now=now,
                                )
                                if self._monitor is not None:
                                    for stir in self._monitor.fire_events(now):
                                        self._logger.emit_rf_stir(stir)
                                        await self._notify(
                                            {"type": "rf_stir", "confidence": stir.confidence,
                                             "location": stir.location,
                                             "magnitude_db": stir.magnitude_db},
                                            target=stir.location,
                                        )
                            elif isinstance(event, RoamEvent):
                                kind = (
                                    "band_switch"
                                    if self._inv.is_same_ap(event.previous_bssid, event.new_bssid)
                                    else "inter_ap"
                                )
                                self._logger.emit_roam(
                                    event, kind=kind,
                                    ssid=self._latest_connection.ssid if self._latest_connection else None,
                                    previous_vendor=lookup_ap_vendor(event.previous_bssid),
                                    new_vendor=lookup_ap_vendor(event.new_bssid),
                                    security=event.security or (
                                        self._latest_connection.security if self._latest_connection else None
                                    ),
                                )
                        except (asyncio.CancelledError, GeneratorExit):
                            raise
                        except Exception as exc:  # noqa: BLE001
                            self._note(f"wifi event warning: {exc}")
                return
            except (asyncio.CancelledError, GeneratorExit):
                raise
            except Exception as exc:  # noqa: BLE001 — supervise & restart poller
                self._note(f"wifi poller restarting after error: {exc}")
                await asyncio.sleep(backoff_s)
                backoff_s = min(10.0, backoff_s * 2.0)

    async def _latency_consumer(self) -> None:
        current_gw: str | None = None
        current_ssid: str | None = None
        current_bssid: str | None = None
        while True:
            # Wait for a known gateway (override wins).
            new_gw: str | None = self._gateway_override
            if new_gw is None:
                for _ in range(60):
                    c = self._latest_connection
                    if c is not None and c.router_ip:
                        new_gw = c.router_ip
                        break
                    await asyncio.sleep(0.5)
            if new_gw is None:
                await asyncio.sleep(5.0)
                continue

            # First bind (None → gw) is silent; a later gw_a → gw_b shift
            # emits a NetworkChangeEvent as a segmentation marker.
            if current_gw is not None and current_gw != new_gw:
                try:
                    self._fire_network_change(
                        previous_router_ip=current_gw,
                        new_router_ip=new_gw,
                        previous_ssid=current_ssid,
                        previous_bssid=current_bssid,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._note(f"network_change hook warning: {exc}")
            current_gw = new_gw
            if self._latest_connection is not None:
                current_ssid = self._latest_connection.ssid
                current_bssid = self._latest_connection.bssid

            poller = LatencyPoller(gateway_ip=new_gw, wan_ip=self._wan_override)
            try:
                async for sample in poller.events():
                    # Rebuild on gateway change, unrouted state, or disassociation (unless pinned).
                    if self._gateway_override is None:
                        live = self._latest_connection
                        live_gw = live.router_ip if live is not None else None
                        if live is None or not live_gw or live_gw != current_gw:
                            poller.stop()
                            if not live_gw:
                                self._latest_gw_rtt_ms = None
                                self._latest_wan_rtt_ms = None
                                self._latest_wan_loss_pct = None
                                if self._outage_tracker is not None and live is not None:
                                    self._outage_tracker.observe_network_change(
                                        ts=sample.ts,
                                        ssid=live.ssid,
                                        gateway_ip=None,
                                    )
                                self._notify_status_change()
                            break
                        if live.ssid is not None:
                            current_ssid = live.ssid
                        if live.bssid is not None:
                            current_bssid = live.bssid
                    had_gw = self._latest_gw_rtt_ms is not None
                    had_wan = self._latest_wan_rtt_ms is not None
                    gw_agg = poller.aggregate("router")
                    wan_agg = poller.aggregate("wan")
                    self._latest_gw_rtt_ms = gw_agg.rtt_ms if gw_agg else None
                    self._latest_wan_rtt_ms = wan_agg.rtt_ms if wan_agg else None
                    self._latest_wan_loss_pct = wan_agg.loss_pct if wan_agg else None
                    if (not had_gw and self._latest_gw_rtt_ms is not None) or (
                        not had_wan and self._latest_wan_rtt_ms is not None
                    ):
                        self._notify_status_change()
                    if self._outage_tracker is not None:
                        self._outage_tracker.observe_sample(
                            target=sample.target,
                            lost=sample.lost,
                            ts=sample.ts,
                            target_ip=sample.target_ip,
                            ssid=current_ssid,
                            gateway_ip=current_gw,
                        )
                    history = list(poller._history.get(sample.target, ()))
                    if not history:
                        continue
                    in_wake_grace = (
                        self._outage_tracker is not None
                        and self._outage_tracker.is_in_wake_grace()
                    )
                    spike = None if in_wake_grace else detect_latency_spike(history)
                    if spike is not None and spike == sample and self._should_fire(
                        "latency_spike", sample.target,
                    ):
                        agg = poller.aggregate(sample.target)
                        rtt_ms = round(sample.rtt_ms or 0.0, 1)
                        self._logger.emit_latency_spike(LatencySpikeEvent(
                            timestamp=sample.ts,
                            target=sample.target,
                            target_ip=sample.target_ip,
                            rtt_ms=rtt_ms,
                            loss_pct=round(agg.loss_pct or 0.0, 1),
                        ))
                        await self._notify(
                            {"type": "latency_spike", "target": sample.target,
                             "rtt_ms": rtt_ms},
                            target=sample.target,
                        )
                    suppress_loss_burst = in_wake_grace or (
                        sample.target == "router"
                        and self._outage_tracker is not None
                        and self._outage_tracker.should_suppress_router_loss(ts=sample.ts)
                    )
                    if (
                        not suppress_loss_burst
                        and sample.lost
                        and detect_loss_burst(history)
                        and self._should_fire("loss_burst", sample.target)
                    ):
                        agg = poller.aggregate(sample.target)
                        loss_pct = round(agg.loss_pct or 0.0, 1)
                        self._logger.emit_loss_burst(LossBurstEvent(
                            timestamp=sample.ts,
                            target=sample.target,
                            target_ip=sample.target_ip,
                            loss_pct=loss_pct,
                            lost_in_window=sum(1 for s in history[-5:] if s.lost),
                        ))
                        await self._notify(
                            {"type": "loss_burst", "target": sample.target,
                             "loss_pct": loss_pct},
                            target=sample.target,
                        )
            except (asyncio.CancelledError, GeneratorExit):
                poller.stop()
                raise
            except Exception:  # noqa: BLE001
                poller.stop()
                await asyncio.sleep(1.0)

    async def _ble_consumer(self) -> None:
        from .ble import BLEPoller, is_ephemeral_token_name, service_data_identity
        from .familiarity import familiarity_key
        backoff_s = 1.0
        while True:
            poller = BLEPoller(
                self._ble_helper_path, presence_gate_s=self._ble_presence_gate_s,
            )
            self._ble_poller = poller
            try:
                async with contextlib.aclosing(poller.events()) as stream:
                    async for event in stream:
                        backoff_s = 1.0
                        try:
                            prev_ble_n = len(self._latest_ble)
                            self._latest_ble = list(getattr(event, "devices", ()) or ())
                            if self._familiarity is not None:
                                for d in self._latest_ble:
                                    if not getattr(d, "is_connected", False):
                                        continue
                                    fkey = familiarity_key(
                                        "ble",
                                        manufacturer_hex=d.manufacturer_hex,
                                        vendor_id=d.vendor_id,
                                        name=d.name,
                                        service_data_id=service_data_identity(d.service_data),
                                        vendor=d.vendor,
                                    )
                                    keys_to_trust: list[str] = []
                                    if fkey and not fkey.startswith("ble:vg:"):
                                        keys_to_trust.append(fkey)
                                    clean_name = (d.name or "").strip()
                                    if clean_name and not is_ephemeral_token_name(clean_name):
                                        vn_none = f"ble:vn:None/{clean_name}"
                                        if vn_none not in keys_to_trust:
                                            keys_to_trust.append(vn_none)
                                    for k in keys_to_trust:
                                        if self._familiarity.trust_state_for(k) != "suspicious":
                                            self._familiarity.mark_trusted(k, kind="ble")
                            if len(self._latest_ble) != prev_ble_n and prev_ble_n == 0:
                                self._notify_status_change()
                            for t_ev in poller.drain_transitions():
                                if isinstance(t_ev, BLEDeviceSeenEvent):
                                    self._logger.emit_ble_device_seen(t_ev)
                                elif isinstance(t_ev, BLEDeviceLeftEvent):
                                    self._logger.emit_ble_device_left(t_ev)
                        except (asyncio.CancelledError, GeneratorExit):
                            raise
                        except Exception as exc:  # noqa: BLE001
                            self._note(f"ble event warning: {exc}")
                return
            except (asyncio.CancelledError, GeneratorExit):
                raise
            except Exception as exc:  # noqa: BLE001
                self._note(f"ble poller restarting after error: {exc}")
                await asyncio.sleep(backoff_s)
                backoff_s = min(10.0, backoff_s * 2.0)
            finally:
                if self._ble_poller is poller:
                    self._ble_poller = None
                poller.stop()

    async def _bonjour_consumer(self) -> None:
        poller = self._bonjour
        if poller is None:
            return
        backoff_s = 1.0
        while True:
            try:
                async for _snap in poller.events():
                    backoff_s = 1.0
                    try:
                        for t_ev in poller.drain_transitions():
                            if not self._mdns_active:
                                continue  # driven only for LAN enrichment
                            if isinstance(t_ev, BonjourServiceSeenEvent):
                                self._logger.emit_bonjour_service_seen(t_ev)
                            elif isinstance(t_ev, BonjourServiceLeftEvent):
                                self._logger.emit_bonjour_service_left(t_ev)
                    except (asyncio.CancelledError, GeneratorExit):
                        raise
                    except Exception as exc:  # noqa: BLE001
                        self._note(f"bonjour event warning: {exc}")
                return
            except (asyncio.CancelledError, GeneratorExit):
                raise
            except Exception as exc:  # noqa: BLE001
                self._note(f"bonjour poller restarting after error: {exc}")
                await asyncio.sleep(backoff_s)
                backoff_s = min(10.0, backoff_s * 2.0)

    async def _lan_consumer(self) -> None:
        from . import lan_classify as _lan_classify
        from . import scene as _scene_mod
        from .companion.lan_bridge import (
            LanSnapshotThrottle,
            build_lan_snapshot_payload,
        )
        from .lan import LANInventoryPoller
        lan_throttle = LanSnapshotThrottle()
        self._lan_snapshot_throttle = lan_throttle
        backoff_s = 1.0
        while True:
            poller = LANInventoryPoller(
                connection_provider=lambda: self._latest_connection,
                bonjour_poller=self._bonjour,
                bonjour_poller_provider=lambda: self._bonjour,
                active_probe_enabled=self._lan_active_probe,
                upnp_fetch_enabled=self._lan_upnp_fetch,
            )
            self._lan = poller
            try:
                async for update in poller.events():
                    backoff_s = 1.0
                    try:
                        prev_lan_n = len(self._latest_lan_hosts)
                        self._latest_lan_hosts = list(update.hosts or ())
                        self._latest_lan_subnet = update.subnet
                        if self._familiarity is not None:
                            cur_scene = _scene_mod.get_scene()
                            cur_ssid = (
                                self._latest_connection.ssid
                                if self._latest_connection is not None
                                else None
                            )
                            for h in self._latest_lan_hosts:
                                if not h.mac or h.mac == "—":
                                    continue
                                fkey = f"lan:{h.mac.lower()}"
                                if (h.is_self or h.is_gateway) and self._familiarity.trust_state_for(fkey) != "suspicious":
                                    self._familiarity.mark_trusted(fkey, kind="lan")
                                best_label = (
                                    getattr(h, "upnp_friendly_name", None)
                                    or h.bonjour_name
                                    or h.hostname
                                )
                                self._familiarity.enrich_lan_host(
                                    fkey,
                                    label=best_label,
                                    device_class=_lan_classify.classify(h),
                                    ip=h.ip,
                                    scene=cur_scene,
                                    ssid=cur_ssid,
                                )
                        if len(self._latest_lan_hosts) != prev_lan_n:
                            self._notify_status_change()
                        for t_ev in poller.drain_transitions():
                            if isinstance(t_ev, LANHostSeenEvent):
                                seen_payload = self._logger.emit_lan_host_seen(t_ev)
                                if seen_payload is not None:
                                    await self._notify(
                                        seen_payload,
                                        target=f"lan:{t_ev.mac.lower()}",
                                    )
                            elif isinstance(t_ev, LANHostLeftEvent):
                                self._logger.emit_lan_host_left(t_ev)
                            elif isinstance(t_ev, LANHostDHCPRotationEvent):
                                self._logger.emit_lan_host_dhcp_rotation(t_ev)
                        if self._companion_sink is not None and update.hosts:
                            conn = self._latest_connection
                            lan_throttle.maybe_publish(
                                self._companion_sink,
                                build_lan_snapshot_payload(
                                    update.hosts,
                                    subnet=update.subnet,
                                    gateway_ip=conn.router_ip if conn else None,
                                    ssid=conn.ssid if conn else None,
                                    familiarity=self._familiarity,
                                ),
                            )
                    except (asyncio.CancelledError, GeneratorExit):
                        raise
                    except Exception as exc:  # noqa: BLE001
                        self._note(f"lan event warning: {exc}")
                return
            except (asyncio.CancelledError, GeneratorExit):
                poller.stop()
                raise
            except Exception as exc:  # noqa: BLE001
                poller.stop()
                self._note(f"lan poller restarting after error: {exc}")
                await asyncio.sleep(backoff_s)
                backoff_s = min(10.0, backoff_s * 2.0)
