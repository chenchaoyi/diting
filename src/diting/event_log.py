"""JSONL event logger shared by `diting monitor` and the TUI.

Single point of truth for the wire format so both modes produce
byte-identical streams. Schema is locale-stable English (event
type names, state strings, field names) — log analysis scripts
should not break when the user toggles DITING_LANG. User-
supplied strings (SSID, AP location names from aps.yaml) flow
through unchanged via ``ensure_ascii=False`` so a Chinese SSID
like ``咖啡馆`` survives readable in the log instead of becoming
``\\u54d6\\u5561\\u9986``.

Durability. File-mode loggers open in append mode with line
buffering AND explicit flush after every write, so each event
hits the kernel page cache before the producer side moves on.
A SIGKILL or hard crash after the flush call does not lose
data — the kernel still writes the cached bytes to disk. Only
a kernel panic or power loss between flush and the next disk
sync window can drop already-emitted events. ``atexit``
registration is the belt-and-suspenders for exit paths that
skip the normal close (Textual exception path, sys.exit on a
worker thread): every file-mode logger registers itself so the
file is closed cleanly even when the host App's on_unmount
does not run.

The logger is forgiving about transient I/O errors — a disk-full
or NFS hiccup must not crash the long-running TUI / monitor. We
log to stderr once per failure class and keep the in-memory
event stream flowing.
"""
from __future__ import annotations

import atexit
import json
import os
import socket
import sys
import weakref
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from pathlib import Path
from typing import IO, Any, Callable

from .familiarity import FamiliarityStore, familiarity_key
from .paths import open_private_append
from .salience import salience as _salience
from .events import (
    BLEDeviceLeftEvent,
    BLEDeviceSeenEvent,
    BonjourServiceLeftEvent,
    BonjourServiceSeenEvent,
    InsightEvent,
    LANActiveProbeConsentedEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LinkStateEvent,
    LossBurstEvent,
    NetworkChangeEvent,
    RFStirEvent,
    RoamEvent,
)
from .models import Connection


def _iso(now: datetime) -> str:
    """Compact ISO-8601 anchored to the producer's LOCAL timezone.

    Naive datetimes (Python's `datetime.now()`) carry the device's
    local clock by convention; aware UTC datetimes get converted
    back to local. Every emitted timestamp therefore looks like
    ``2026-05-08T08:50:31.123456+08:00`` — the wall-clock value is
    immediately readable to the user reading the file in the
    timezone they were sitting in, *and* the explicit ``+08:00``
    offset means downstream cross-timezone analysis (sorting,
    AI consumers, comparing logs across machines) stays correct
    via standard ISO-8601 parsing.

    Earlier versions wrote either naive-as-UTC (the bug we just
    fixed) or true UTC. The latter forced every reader to do
    mental arithmetic when grepping their own log; the user
    explicitly asked to swap to local+offset, which gives both
    sides what they need.
    """
    if now.tzinfo is None:
        now = now.astimezone()       # naive → local-aware
    else:
        now = now.astimezone()       # aware → local-aware (no-op tz already local)
    return now.isoformat()


def _link_quality(conn: "Connection") -> dict[str, Any]:
    """Steady-state signal quality from a Connection, for the local JSONL
    (capture-context). Every key here is in LOCAL_ONLY_FIELDS — stripped
    before the companion wire. Absent connection fields are omitted (not
    measured); SNR is derived from rssi − noise when both are present."""
    q: dict[str, Any] = {}
    pairs = (
        ("rssi_dbm", conn.rssi_dbm),
        ("noise_dbm", conn.noise_dbm),
        ("tx_rate_mbps", conn.tx_rate_mbps),
        ("channel", conn.channel),
        ("channel_width_mhz", conn.channel_width_mhz),
        ("channel_band", conn.channel_band),
        ("phy_mode", conn.phy_mode),
    )
    for key, val in pairs:
        if val is not None:
            q[key] = val
    if conn.rssi_dbm is not None and conn.noise_dbm is not None:
        q["snr_db"] = conn.rssi_dbm - conn.noise_dbm
    return q


def build_monitors_manifest(
    *,
    wifi: bool = True,
    scan_interval_s: float | None = None,
    ble: bool = False,
    ble_gate_s: float | None = None,
    lan: bool = False,
    latency: bool = True,
    latency_targets: tuple[str, ...] = ("gateway", "wan"),
    rf_stir: bool = True,
) -> dict[str, Any]:
    """Build the `session_meta.monitors` manifest (capture-context). Each
    signal source maps to `{"active": bool, …}`; `active` is the load-bearing
    field — it lets a consumer read "no rf_stir events" as "monitored & quiet"
    rather than "never monitored". Callers pass what they actually wired up."""
    wifi_obj: dict[str, Any] = {"active": bool(wifi)}
    if wifi and scan_interval_s is not None:
        wifi_obj["scan_interval_s"] = scan_interval_s
    ble_obj: dict[str, Any] = {"active": bool(ble)}
    if ble and ble_gate_s is not None:
        ble_obj["presence_gate_s"] = ble_gate_s
    latency_obj: dict[str, Any] = {"active": bool(latency)}
    if latency:
        latency_obj["targets"] = list(latency_targets)
    return {
        "wifi": wifi_obj,
        "ble": ble_obj,
        "lan": {"active": bool(lan)},
        "latency": latency_obj,
        "rf_stir": {"active": bool(rf_stir)},
    }


class EventLogger:
    """Append-only JSONL emitter for diting events.

    Construct with ``EventLogger.to_path(path)`` for a file sink,
    ``EventLogger.to_stdout()`` for stdout (the historical monitor
    behaviour), or ``EventLogger.disabled()`` for a no-op (the
    TUI default — opt in via ``--log`` or DITING_LOG).

    All ``emit_*`` calls are best-effort: an exception writing to
    the sink is logged once and then swallowed so the producer
    side keeps running. Callers can ignore the return value.
    """

    def __init__(
        self,
        sink: IO[str] | None,
        *,
        owns_sink: bool = False,
        path: str | Path | None = None,
        max_bytes: int | None = None,
        max_backups: int = 3,
    ) -> None:
        self._sink = sink
        self._owns_sink = owns_sink
        self._path: Path | None = Path(path) if path is not None else None
        self._max_bytes: int | None = max_bytes if (max_bytes and max_bytes > 0) else None
        self._max_backups: int = max(1, max_backups)
        self._bytes_written: int = 0
        if self._path is not None and self._max_bytes is not None:
            try:
                self._bytes_written = self._path.stat().st_size
            except OSError:
                self._bytes_written = 0
        # Last associated BSSID (lower-cased), used to derive
        # link_state edges from raw ConnectionUpdate snapshots.
        # Starts at the sentinel _UNSET so the very first poll
        # always emits an initial state — useful for seeing
        # "session began on AP X" in long-running logs. After that
        # we only emit on connect/disconnect transitions; BSSID-
        # to-BSSID changes go through emit_roam instead.
        self._last_assoc_bssid: str | None | object = _UNSET
        self._last_associated: bool | object = _UNSET
        self._io_failed: bool = False
        self._closed: bool = False
        # Session-meta is written exactly once, on first call. The
        # idempotency flag lets callers ask for it unconditionally
        # without double-writing if the codepath fires twice. Cached
        # so size-based log rotation can replay context into the new file.
        self._session_meta_written: bool = False
        self._last_session_meta: dict[str, Any] | None = None
        # capture-sampling: last-emit wall-clock for the throttled local-only
        # periodic samples. None until the first emit.
        self._last_link_sample: datetime | None = None
        self._last_scan_summary: datetime | None = None
        # Taps: each receives every emitted payload dict (a copy) just before
        # it is written, so they forward/observe the exact bytes the JSONL
        # writer produces — no second serialiser to drift. Any registered
        # observer makes the logger build + tap payloads even with no file
        # sink. The companion sink registers via set_observer (a single
        # back-compat slot it manages); the insight engine registers via
        # add_observer. Both coexist.
        self._observers: "list[Callable[[dict[str, Any]], None]]" = []
        self._primary_observer: "Callable[[dict[str, Any]], None] | None" = None
        # Optional familiarity/baseline store. When wired (by the CLI), seen
        # events get classified (first_time / occasional / habitual /
        # returning) against the entity's persisted history and left events
        # fold their dwell into the store. None in tests / disabled paths,
        # where the seen events simply carry no `familiarity` field.
        self._familiarity: "FamiliarityStore | None" = None

    # ---------- factories ----------

    @classmethod
    def to_path(
        cls,
        path: str,
        *,
        max_bytes: int | None = None,
        max_backups: int = 3,
    ) -> "EventLogger":
        """Open ``path`` in append mode with line buffering and optional
        size-based rotation (defaults to ``DITING_LOG_MAX_MB``, 50 MiB; set
        ``0`` to disable). Rotated backups preserve ``0600`` permissions."""
        if max_bytes is None:
            raw_mb = os.environ.get("DITING_LOG_MAX_MB", "").strip()
            if raw_mb:
                try:
                    mb = float(raw_mb)
                    max_bytes = int(mb * 1024 * 1024) if mb > 0 else 0
                except ValueError:
                    max_bytes = 50 * 1024 * 1024
            else:
                max_bytes = 50 * 1024 * 1024
        resolved = os.path.expanduser(path)
        sink = open_private_append(resolved, mode=0o600)
        logger = cls(
            sink,
            owns_sink=True,
            path=resolved,
            max_bytes=max_bytes,
            max_backups=max_backups,
        )
        # Weakref so we don't keep the logger alive past intended
        # explicit close(); atexit just needs a function it can
        # call, not the logger object itself.
        ref = weakref.ref(logger)

        def _atexit_close() -> None:
            obj = ref()
            if obj is not None:
                obj.close()

        atexit.register(_atexit_close)
        return logger

    @classmethod
    def to_stdout(cls) -> "EventLogger":
        return cls(sys.stdout, owns_sink=False)

    @classmethod
    def disabled(cls) -> "EventLogger":
        """No-op logger. ``emit_*`` calls return immediately;
        useful as a default in code paths that want a logger
        attribute they can call unconditionally."""
        return cls(None, owns_sink=False)

    # ---------- public emit surface ----------

    def emit_session_meta(
        self,
        *,
        scene: str,
        scene_source: str,
        ssid: str | None = None,
        gateway_ip: str | None = None,
        monitors: "dict[str, Any] | None" = None,
        permissions: "dict[str, Any] | None" = None,
        now: datetime | None = None,
    ) -> None:
        """Write the JSONL session header. Idempotent — only the
        first call per logger emits.

        Called by the CLI immediately after constructing the logger,
        before any other ``emit_*``. Downstream tools (the analyzer,
        the ``--for-llm`` bundle, third-party ``jq`` consumers) read
        this line to know what kind of environment the data came
        from. Per-event lines don't carry the scene, only this
        header does — keeps JSONL size honest at scale.

        Fields included are those listed in
        ``openspec/specs/event-log/spec.md``. PII surface kept
        intentionally narrow: hostname is in (anonymizable downstream);
        BSSID is NOT (could doxx physical location).
        """
        if not self._can_write_file() and not self._observers:
            return
        if self._session_meta_written:
            return
        if now is None:
            now = datetime.now().astimezone()
        try:
            version = _pkg_version("diting")
        except PackageNotFoundError:
            # Editable install in a worktree where the dist-info
            # hasn't been laid down (rare; CI / source checkouts).
            # Surface as "unknown" rather than crash session header.
            version = "unknown"
        payload: dict[str, Any] = {
            "ts": _iso(now),
            "type": "session_meta",
            "scene": scene,
            "scene_source": scene_source,
            "diting_version": version,
            "ssid": ssid,
            "gateway_ip": gateway_ip,
            "hostname": socket.gethostname(),
        }
        # capture-context: monitoring-coverage manifest so downstream tools can
        # read "no rf_stir" as "monitored & quiet" vs "never monitored".
        if monitors is not None:
            payload["monitors"] = monitors
        if permissions is not None:
            payload["permissions"] = permissions
        self._last_session_meta = dict(payload)
        self._emit(payload)
        self._session_meta_written = True

    def emit_connection_update(
        self,
        conn: Connection | None,
        *,
        now: datetime | None = None,
        vendor: str | None = None,
    ) -> None:
        """Synthesise link_state events from a connection snapshot.

        Edge-triggered: a transition between unassociated and
        associated produces one event. BSSID-to-BSSID changes
        within the same session do NOT — those are surfaced as
        roam events by the consumer separately, and emitting a
        link_state too would double-count the same observation.

        ``vendor`` is the manufacturer name resolved from the
        BSSID's OUI prefix (caller's responsibility — keeps the
        logger free of inventory/network dependencies). Included
        verbatim in the associated-state payload when supplied.
        """
        if not self._can_write_file() and not self._observers:
            return
        if now is None:
            now = datetime.now(timezone.utc)
        is_assoc = conn is not None
        new_bssid = conn.bssid.lower() if conn and conn.bssid else None
        prev_assoc = self._last_associated
        if prev_assoc is _UNSET:
            # First poll: emit a synthetic "associated" if we have
            # a connection (even if BSSID is redacted by macOS TCC),
            # else stay quiet.
            if is_assoc and conn is not None:
                payload = {
                    "ts": _iso(now),
                    "type": "link_state",
                    "state": "associated",
                    "ssid": conn.ssid,
                    "bssid": new_bssid,
                }
                if vendor:
                    payload["vendor"] = vendor
                if conn.security:
                    payload["security"] = conn.security
                q = _link_quality(conn)
                if q:
                    payload["quality"] = q  # local-only nested object
                self._emit(payload)
            self._last_associated = is_assoc
            self._last_assoc_bssid = new_bssid
            return
        if prev_assoc == is_assoc:
            # Either still disassociated or still associated (possibly on a
            # different BSSID which roam handles, or transient BSSID redaction
            # which must NOT fire false disassociated / deauth_storm).
            self._last_assoc_bssid = new_bssid
            return
        if not is_assoc:
            self._emit({
                "ts": _iso(now),
                "type": "link_state",
                "state": "disassociated",
                "ssid": None,
                "bssid": None,
            })
        else:
            assert conn is not None
            payload = {
                "ts": _iso(now),
                "type": "link_state",
                "state": "associated",
                "ssid": conn.ssid,
                "bssid": new_bssid,
            }
            if vendor:
                payload["vendor"] = vendor
            if conn.security:
                payload["security"] = conn.security  # desktop-local (see above)
            q = _link_quality(conn)
            if q:
                payload["quality"] = q  # local-only nested object
            self._emit(payload)
        self._last_associated = is_assoc
        self._last_assoc_bssid = new_bssid

    def emit_link_state(self, event: LinkStateEvent) -> None:
        """Emit a pre-built LinkStateEvent. Provided for callers
        that already produce the event dataclass and want their
        own state-machine; the connection-update path above is
        what wifi consumers should normally use."""
        if not self._can_write_file() and not self._observers:
            return
        self._emit({
            "ts": _iso(event.timestamp),
            "type": "link_state",
            "state": event.state,
            "ssid": event.ssid,
            "bssid": event.bssid.lower() if event.bssid else None,
        })

    def emit_roam(
        self,
        event: RoamEvent,
        *,
        kind: str | None = None,
        ssid: str | None = None,
        previous_vendor: str | None = None,
        new_vendor: str | None = None,
        security: str | None = None,
    ) -> None:
        """Emit a roam event with optional context.

        ``kind`` discriminates 'band_switch' (same physical AP,
        different radio) vs 'inter_ap' (different physical AP) —
        the caller computes this from inventory.

        ``ssid`` is the network name at roam time. Carried so a
        log reader can spot SSID changes that imply a different
        physical network (rare, but it does happen — same SSID
        across home and office triggers seamless laptop roams
        the user did not intend).

        ``previous_vendor`` / ``new_vendor`` are the manufacturer
        names resolved from the two BSSIDs' OUI prefixes. A
        vendor change across a roam (e.g. Xiaomi → Aruba) is the
        clearest single signal that the user has crossed between
        physically separate networks.
        """
        new_bssid_l = event.new_bssid.lower() if event.new_bssid else None
        fam = event.familiarity
        if fam is None:
            fam = self._classify_seen(
                familiarity_key("ap", bssid=new_bssid_l),
                "ap",
                event.timestamp,
            )
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "roam",
            "previous_bssid": (
                event.previous_bssid.lower()
                if event.previous_bssid else None
            ),
            "new_bssid": (
                event.new_bssid.lower() if event.new_bssid else None
            ),
            "previous_channel": event.previous_channel,
            "new_channel": event.new_channel,
        }
        if kind is not None:
            payload["kind"] = kind
        if ssid is not None:
            payload["ssid"] = ssid
        # The new schema carries the SSID on each side of the
        # roam (added in wifi-event-ssid-and-name-enrichment). Emit
        # when set; skip when None so old log entries stay
        # diff-stable against pre-enrichment runs.
        if event.previous_ssid is not None:
            payload["previous_ssid"] = event.previous_ssid
        if event.new_ssid is not None:
            payload["new_ssid"] = event.new_ssid
        if previous_vendor:
            payload["previous_vendor"] = previous_vendor
        if new_vendor:
            payload["new_vendor"] = new_vendor
        eff_sec = security if security is not None else getattr(event, "security", None)
        if eff_sec:
            payload["security"] = eff_sec
        if fam is not None:
            payload["familiarity"] = fam
        self._emit(payload)

    def emit_rf_stir(self, event: RFStirEvent) -> None:
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "rf_stir",
            "magnitude_db": event.magnitude_db,
            "location": event.location,
            "bssid": event.bssid.lower() if event.bssid else None,
            "duration_s": event.duration_s,
            "confidence": event.confidence,
            "mode": event.mode,
        }
        # SSID added in wifi-event-ssid-and-name-enrichment. Emit
        # when set; skip when None so old log entries stay
        # diff-stable against pre-enrichment runs.
        if event.ssid is not None:
            payload["ssid"] = event.ssid
        self._emit(payload)

    def emit_latency_spike(self, event: LatencySpikeEvent) -> None:
        if not self._can_write_file() and not self._observers:
            return
        self._emit({
            "ts": _iso(event.timestamp),
            "type": "latency_spike",
            "target": event.target,
            "target_ip": event.target_ip,
            "rtt_ms": event.rtt_ms,
            "loss_pct": event.loss_pct,
        })

    def emit_loss_burst(self, event: LossBurstEvent) -> None:
        if not self._can_write_file() and not self._observers:
            return
        self._emit({
            "ts": _iso(event.timestamp),
            "type": "loss_burst",
            "target": event.target,
            "target_ip": event.target_ip,
            "loss_pct": event.loss_pct,
            "lost_in_window": event.lost_in_window,
        })

    def emit_network_change(self, event: NetworkChangeEvent) -> None:
        """Emit a subnet-change event. The TUI fires one whenever
        the gateway IP transitions — even within the same SSID —
        so downstream readers can split per-network statistics
        cleanly.
        """
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "network_change",
            "previous_router_ip": event.previous_router_ip,
            "new_router_ip": event.new_router_ip,
        }
        if event.previous_ssid is not None:
            payload["previous_ssid"] = event.previous_ssid
        if event.new_ssid is not None:
            payload["new_ssid"] = event.new_ssid
        if event.previous_bssid is not None:
            payload["previous_bssid"] = event.previous_bssid.lower()
        if event.new_bssid is not None:
            payload["new_bssid"] = event.new_bssid.lower()
        self._emit(payload)

    # ---------- BLE / Bonjour / LAN transition events ----------
    #
    # All seven follow the same shape as the existing emit methods:
    # locale-stable English `type` value, snake_case keys, None
    # fields omitted, tuple fields emit as JSON arrays even when
    # empty. The no-op (sink=None) logger silently swallows all
    # seven, matching the existing methods' contract.

    def emit_ble_device_seen(self, event: BLEDeviceSeenEvent) -> None:
        # Classify against the payload-fusion key (manufacturer payload, not
        # the rotating UUID) before the sink guard so the baseline keeps
        # building even when logging is disabled.
        key = familiarity_key(
            "ble",
            manufacturer_hex=event.manufacturer_hex,
            vendor_id=event.vendor_id,
            name=event.name,
            service_data_id=event.service_data_id,
            vendor=event.vendor,
        )
        fam = event.familiarity
        if fam is None:
            fam = self._classify_seen(key, "ble", event.timestamp)
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "ble_device_seen",
            "identifier": event.identifier,
            "service_categories": list(event.service_categories),
        }
        if event.name is not None:
            payload["name"] = event.name
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if event.rssi_dbm is not None:
            payload["rssi_dbm"] = event.rssi_dbm
        # Device type under `device_type`, NOT `type` — the envelope
        # already owns `type` for the event kind. Optional + None-omitted.
        if event.device_type is not None:
            payload["device_type"] = event.device_type
        if event.device_class is not None:
            payload["device_class"] = event.device_class
        if event.at_launch:
            payload["at_launch"] = True
        sid = self._stable_id(key)
        if isinstance(key, str) and key.startswith("ble:sd:"):
            payload["trust_key"] = key
        elif (
            sid is not None
            and isinstance(key, str)
            and key.startswith("ble:")
            and not key.startswith(("ble:vg:", "ble:vn:"))
        ):
            payload["trust_key"] = sid
        if fam is not None:
            payload["familiarity"] = fam
        if sid is not None:
            payload["stable_id"] = sid
        self._emit(payload)

    def emit_ble_device_left(self, event: BLEDeviceLeftEvent) -> None:
        key = familiarity_key(
            "ble",
            manufacturer_hex=event.manufacturer_hex,
            vendor_id=event.vendor_id,
            name=event.name,
            service_data_id=event.service_data_id,
            vendor=event.vendor,
        )
        self._observe_left(key, event.seen_for_seconds)
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "ble_device_left",
            "identifier": event.identifier,
            "service_categories": list(event.service_categories),
            "seen_for_seconds": round(event.seen_for_seconds, 1),
        }
        if event.name is not None:
            payload["name"] = event.name
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if event.last_rssi_dbm is not None:
            payload["last_rssi_dbm"] = event.last_rssi_dbm
        if event.device_type is not None:
            payload["device_type"] = event.device_type
        if event.device_class is not None:
            payload["device_class"] = event.device_class
        sid = self._stable_id(key)
        if sid is not None:
            payload["stable_id"] = sid
        self._emit(payload)

    def emit_bonjour_service_seen(self, event: BonjourServiceSeenEvent) -> None:
        # Key on the (service_type, instance name) pair: a Bonjour instance
        # name is part of the protocol identity here, not a free-text display
        # label — same instance re-advertising is the same logical service.
        fam = event.familiarity
        if fam is None:
            fam = self._classify_seen(
                familiarity_key(
                    "bonjour",
                    service=f"{event.service_type}/{event.name}",
                ),
                "bonjour",
                event.timestamp,
            )
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "bonjour_service_seen",
            "service_type": event.service_type,
            "name": event.name,
            "addresses": list(event.addresses),
        }
        if event.host is not None:
            payload["host"] = event.host
        if event.category is not None:
            payload["category"] = event.category
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if fam is not None:
            payload["familiarity"] = fam
        self._emit(payload)

    def emit_bonjour_service_left(self, event: BonjourServiceLeftEvent) -> None:
        self._observe_left(
            familiarity_key(
                "bonjour", service=f"{event.service_type}/{event.name}",
            ),
            event.seen_for_seconds,
        )
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "bonjour_service_left",
            "service_type": event.service_type,
            "name": event.name,
            "seen_for_seconds": round(event.seen_for_seconds, 1),
        }
        if event.host is not None:
            payload["host"] = event.host
        if event.category is not None:
            payload["category"] = event.category
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        self._emit(payload)

    def _enrich_lan_payload_identity(
        self,
        payload: dict[str, Any],
        *,
        key: str | None,
        device_class: str | None,
        upnp_friendly_name: str | None,
    ) -> None:
        store = self._familiarity
        alias = store.alias_for(key) if (store is not None and key is not None) else None
        rec_fn = getattr(store, "record", None) if store is not None else None
        rec = rec_fn(key) if (callable(rec_fn) and key is not None) else None
        resolved_cls = device_class or getattr(rec, "device_class", None)
        if isinstance(alias, str) and alias.strip():
            payload["alias"] = alias.strip()
        if isinstance(resolved_cls, str) and resolved_cls.strip():
            payload["device_class"] = resolved_cls.strip()
        if isinstance(upnp_friendly_name, str) and upnp_friendly_name.strip():
            payload["upnp_friendly_name"] = upnp_friendly_name.strip()

    def emit_lan_host_seen(self, event: LANHostSeenEvent) -> dict[str, Any] | None:
        from . import scene as _scene_mod

        key = familiarity_key("lan", mac=event.mac)
        fam = event.familiarity
        if fam is None:
            fam = self._classify_seen(key, "lan", event.timestamp)
        store = self._familiarity
        if store is not None and key is not None:
            best_label = (
                event.upnp_friendly_name
                or event.bonjour_name
                or event.hostname
            )
            store.enrich_lan_host(
                key,
                label=best_label,
                device_class=event.device_class,
                ip=event.ip,
                scene=_scene_mod.get_scene(),
            )
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "lan_host_seen",
            "mac": event.mac.lower(),
            "ip": event.ip,
            "is_randomised_mac": event.is_randomised_mac,
        }
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if event.hostname is not None:
            payload["hostname"] = event.hostname
        if event.bonjour_name is not None:
            payload["bonjour_name"] = event.bonjour_name
        self._enrich_lan_payload_identity(
            payload,
            key=key,
            device_class=event.device_class,
            upnp_friendly_name=event.upnp_friendly_name,
        )
        if fam is not None:
            payload["familiarity"] = fam
        sid = self._stable_id(key)
        if sid is not None:
            payload["stable_id"] = sid
        if not self._can_write_file() and not self._observers:
            return payload
        self._emit(payload)
        return payload

    def emit_lan_host_left(self, event: LANHostLeftEvent) -> None:
        key = familiarity_key("lan", mac=event.mac)
        self._observe_left(key, event.seen_for_seconds)
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "lan_host_left",
            "mac": event.mac.lower(),
            "ip": event.ip,
            "is_randomised_mac": event.is_randomised_mac,
            "seen_for_seconds": round(event.seen_for_seconds, 1),
        }
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if event.hostname is not None:
            payload["hostname"] = event.hostname
        if event.bonjour_name is not None:
            payload["bonjour_name"] = event.bonjour_name
        if event.last_reachable_ago_seconds is not None:
            payload["last_reachable_ago_seconds"] = round(
                event.last_reachable_ago_seconds, 1,
            )
        self._enrich_lan_payload_identity(
            payload,
            key=key,
            device_class=event.device_class,
            upnp_friendly_name=event.upnp_friendly_name,
        )
        sid = self._stable_id(key)
        if sid is not None:
            payload["stable_id"] = sid
        self._emit(payload)

    def emit_lan_host_dhcp_rotation(
        self, event: LANHostDHCPRotationEvent,
    ) -> None:
        if not self._can_write_file() and not self._observers:
            return
        key = familiarity_key("lan", mac=event.mac)
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "lan_host_dhcp_rotation",
            "mac": event.mac.lower(),
            "previous_ip": event.previous_ip,
            "new_ip": event.new_ip,
        }
        if event.vendor is not None:
            payload["vendor"] = event.vendor
        if event.hostname is not None:
            payload["hostname"] = event.hostname
        if event.bonjour_name is not None:
            payload["bonjour_name"] = event.bonjour_name
        self._enrich_lan_payload_identity(
            payload,
            key=key,
            device_class=event.device_class,
            upnp_friendly_name=event.upnp_friendly_name,
        )
        sid = self._stable_id(key)
        if sid is not None:
            payload["stable_id"] = sid
        self._emit(payload)

    def emit_lan_active_probe_consented(
        self, event: LANActiveProbeConsentedEvent,
    ) -> None:
        """Audit-trail entry: user explicitly consented to a one-shot
        LAN active-probe in public scene. See proposal D3 / D12 in
        `openspec/changes/expand-lan-identification/design.md`.
        """
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "lan_active_probe_consented",
            "scene": event.scene,
            "nbns_packets": event.nbns_packets,
            "ssdp_packets": event.ssdp_packets,
            "mdns_packets": event.mdns_packets,
        }
        if event.ssid is not None:
            payload["ssid"] = event.ssid
        self._emit(payload)

    def emit_insight(self, event: "InsightEvent") -> None:
        """Emit a synthesized insight. ``code`` + ``severity`` are locale-stable;
        ``detail`` rides as a single nested object so the JSONL line mirrors the
        `companion-protocol` wire shape exactly:
        ``{"type":"insight","code":…,"severity":…,"detail":{…}}``. The key is
        omitted when ``detail`` is empty. Salience is stamped from severity by
        ``_emit`` like any event."""
        if not self._can_write_file() and not self._observers:
            return
        payload: dict[str, Any] = {
            "ts": _iso(event.timestamp),
            "type": "insight",
            "code": event.code,
            "severity": event.severity,
        }
        if event.detail:
            payload["detail"] = dict(event.detail)
        self._emit(payload)

    def set_observer(self, observer: "Callable[[dict[str, Any]], None] | None") -> None:
        """Register (or clear) the single back-compat observer slot.

        The companion sink uses this so it forwards the exact dict the JSONL
        writer emits; re-pairing calls it again to swap the sink. It manages
        ONLY its own slot — observers registered via :meth:`add_observer`
        (e.g. the insight engine) are left untouched. The observer is
        best-effort and must never raise into the logger; exceptions from it
        are swallowed.
        """
        if self._primary_observer is not None:
            self.remove_observer(self._primary_observer)
        self._primary_observer = observer
        if observer is not None:
            self.add_observer(observer)

    def add_observer(self, observer: "Callable[[dict[str, Any]], None]") -> None:
        """Register an additional payload tap. Idempotent."""
        if observer not in self._observers:
            self._observers.append(observer)

    def remove_observer(self, observer: "Callable[[dict[str, Any]], None]") -> None:
        """Deregister a tap; no-op if it was not registered."""
        try:
            self._observers.remove(observer)
        except ValueError:
            pass

    def set_familiarity_store(
        self, store: "FamiliarityStore | None",
    ) -> None:
        """Wire (or clear) the familiarity/baseline store. When set, seen
        events are classified against it and left events fold their dwell.
        The CLI owns the store's lifecycle (construct + periodic/shutdown
        flush); the logger only observes."""
        self._familiarity = store

    def _stable_id(self, key: str | None) -> str | None:
        if self._familiarity is None or not key:
            return None
        # Coarse vendor-group (`ble:vg:`) and shared model-name (`ble:vn:`)
        # keys are NOT hardware-unique per-device tokens — emitting a
        # `stable_id` for them would make unrelated people's headphones
        # (e.g. "WH-1000XM5") look like the same tracker across locations.
        if key.startswith(("ble:vg:", "ble:vn:")):
            return None
        return self._familiarity.stable_id_for(key)

    def _classify_seen(self, key: str | None, kind: str, now: datetime) -> str | None:
        """Classify a seen sighting against the store (None when no store).
        Runs even when the logger has no sink so the baseline keeps building
        across logging-disabled sessions; the returned class is only stamped
        onto the payload when something is actually consuming events."""
        store = self._familiarity
        if store is None:
            return None
        try:
            return store.observe_seen(key, kind, now)
        except Exception:  # the store must never break logging
            return None

    def _observe_left(self, key: str | None, dwell_s: float) -> None:
        store = self._familiarity
        if store is None or key is None:
            return
        try:
            store.observe_left(key, dwell_s)
        except Exception:
            pass

    # ---------- lifecycle ----------

    def _can_write_file(self) -> bool:
        """True if this logger has an open sink OR owns a file path that can
        be lazily reopened after a transient rotation error."""
        return self._sink is not None or (
            not self._closed and self._path is not None and self._owns_sink
        )

    def close(self) -> None:
        """Flush and close a file sink. Stdout / no-op are left
        alone. Idempotent — safe to call from multiple teardown
        paths in the TUI."""
        self._closed = True
        sink = self._sink
        if sink is not None and self._owns_sink:
            try:
                sink.flush()
                sink.close()
            except OSError:
                pass
        self._sink = None

    # ---------- internals ----------

    def _emit(self, payload: dict[str, Any]) -> None:
        """Tap every observer (best-effort) then write to the sink if any.
        Every emitted payload flows through here."""
        # Stamp the salience tier centrally, downstream of the per-event
        # `familiarity` stamp — so both the observer taps and the JSONL writer
        # see the same ranked dict, computed once. Omitted (None) for types the
        # scorer abstains on, keeping the key set stable.
        if "salience" not in payload:
            tier = _salience(payload)
            if tier is not None:
                payload["salience"] = tier
        for observer in self._observers:
            try:
                observer(dict(payload))
            except Exception:  # an observer must never break logging
                pass
        if self._can_write_file():
            self._write(payload)

    def _emit_local(self, payload: dict[str, Any]) -> None:
        """Write a local-only event to the JSONL sink, bypassing the observer
        fan-out (companion / insight taps) and salience stamping. For event
        types that exist only in the local log (`link_sample`, `scan_summary`)
        and must never reach the versioned companion wire."""
        if self._can_write_file():
            self._write(payload)

    def emit_link_sample(
        self,
        conn: "Connection | None",
        *,
        now: datetime | None = None,
        interval_s: float = 60.0,
    ) -> None:
        """Throttled periodic quality sample while associated (capture-sampling).
        Local-only. Drops calls that arrive before `interval_s` elapses, so a
        per-poll caller yields at most one sample per cadence window."""
        if not self._can_write_file():
            return
        if conn is None or conn.bssid is None:
            return
        if now is None:
            now = datetime.now(timezone.utc)
        last = self._last_link_sample
        if last is not None and (now - last).total_seconds() < interval_s:
            return
        q = _link_quality(conn)
        if not q:
            return
        self._last_link_sample = now
        self._emit_local({
            "ts": _iso(now),
            "type": "link_sample",
            "bssid": conn.bssid.lower(),
            "quality": q,
        })

    def emit_scan_summary(
        self,
        *,
        neighbor_count: int,
        co_channel_count: int | None,
        current_channel: int | None,
        now: datetime | None = None,
        interval_s: float = 60.0,
    ) -> None:
        """Throttled per-scan neighborhood summary (capture-sampling).
        Local-only. `co_channel_count` is null when not associated / channel
        unknown."""
        if not self._can_write_file():
            return
        if now is None:
            now = datetime.now(timezone.utc)
        last = self._last_scan_summary
        if last is not None and (now - last).total_seconds() < interval_s:
            return
        self._last_scan_summary = now
        self._emit_local({
            "ts": _iso(now),
            "type": "scan_summary",
            "neighbor_count": neighbor_count,
            "co_channel_count": co_channel_count,
            "current_channel": current_channel,
        })

    def _rotate_if_needed(self, incoming_bytes: int) -> None:
        if (
            self._path is None
            or self._max_bytes is None
            or not self._owns_sink
            or self._sink is None
        ):
            return
        if self._bytes_written + incoming_bytes <= self._max_bytes:
            return
        old_sink = self._sink
        # Clear self._sink BEFORE closing/reopening so if open_private_append
        # raises OSError, a subsequent _write never touches a closed handle.
        self._sink = None
        try:
            old_sink.flush()
        except (OSError, ValueError):
            pass
        try:
            old_sink.close()
        except (OSError, ValueError):
            pass
        base = self._path
        # Shift numbered backups: .(N-1) -> .N, ..., .1 -> .2, base -> .1
        for idx in range(self._max_backups, 1, -1):
            src = Path(f"{base}.{idx - 1}")
            dst = Path(f"{base}.{idx}")
            if src.exists():
                try:
                    os.replace(src, dst)
                except OSError:
                    pass
        rotated = False
        if base.exists():
            try:
                os.replace(base, Path(f"{base}.1"))
                rotated = True
            except OSError:
                pass
        self._sink = open_private_append(base, mode=0o600)
        if rotated:
            self._bytes_written = 0
            # Replay session_meta directly into the fresh rotated file (without
            # notifying observers) so post-rotation logs retain scene/coverage context.
            if self._last_session_meta is not None:
                meta = dict(self._last_session_meta)
                meta["ts"] = _iso(datetime.now().astimezone())
                meta_line = json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n"
                try:
                    self._sink.write(meta_line)
                    self._sink.flush()
                    self._bytes_written = len(meta_line.encode("utf-8"))
                except OSError:
                    pass
        else:
            try:
                self._bytes_written = base.stat().st_size if base.exists() else 0
            except OSError:
                self._bytes_written = 0

    def _write(self, payload: dict[str, Any]) -> None:
        sink = self._sink
        if sink is None:
            if not self._closed and self._path is not None and self._owns_sink:
                try:
                    sink = open_private_append(self._path, mode=0o600)
                    self._sink = sink
                    self._bytes_written = (
                        self._path.stat().st_size if self._path.exists() else 0
                    )
                except OSError as exc:
                    if not self._io_failed:
                        print(
                            f"diting: event log write failed: {exc}",
                            file=sys.stderr,
                        )
                        self._io_failed = True
                    return
            else:
                return
        try:
            line = json.dumps(
                payload,
                separators=(",", ":"),
                ensure_ascii=False,
            )
            encoded = (line + "\n").encode("utf-8")
            self._rotate_if_needed(len(encoded))
            sink = self._sink
            if sink is None:
                return
            sink.write(line + "\n")
            self._bytes_written += len(encoded)
            try:
                sink.flush()
            except (OSError, ValueError):
                pass
        except (OSError, ValueError) as exc:
            if not self._io_failed:
                print(
                    f"diting: event log write failed: {exc}",
                    file=sys.stderr,
                )
                self._io_failed = True


# Sentinel separate from None so the very first ConnectionUpdate
# can emit a synthetic "associated" event without a prior poll
# being treated as "previously associated to None" (which would
# mean the next None update is a no-op disassociate).
_UNSET = object()
