"""Which events are worth forwarding to the phone.

Reuses the ``_watchdog`` primitives so "worth a push" stays aligned with
"worth a macOS banner": the same per-(type, target) silence window
coalesces bursts, and ``rf_stir`` rides the same confidence gate. Routine
high-volume departures (``*_left``), the ``session_meta`` header, and the
audit-only ``lan_active_probe_consented`` are not pushed by default.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from .._watchdog import SilenceClock, WatchdogConfig, should_notify_stir
from ..salience import LOW, meets_threshold

if TYPE_CHECKING:
    from ..familiarity import FamiliarityStore

# Event types worth forwarding to the phone by default.
DEFAULT_PUSH_TYPES: frozenset[str] = frozenset({
    "roam",
    "link_state",
    "latency_spike",
    "loss_burst",
    "rf_stir",
    "network_change",
    "ble_device_seen",
    "bonjour_service_seen",
    "lan_host_seen",
    "lan_host_dhcp_rotation",
    "insight",
})

# High-volume discovery / routine transition events that still sync to the
# mobile timeline (via relay + WSS with X-Diting-Silent: 1) without ringing
# an audible lock-screen APNs doorbell.
SILENT_SYNC_TYPES: frozenset[str] = frozenset({
    "bonjour_service_seen",
    "ble_device_seen",
    "lan_host_dhcp_rotation",
    "roam",
    "network_change",
    "link_state",
})

# Seconds after a `network_change` during which newly discovered LAN hosts are
# downgraded to silent sync so joining a busy Wi-Fi does not flood lock screens.
DEFAULT_NETWORK_WARMUP_S = 60.0

_TRACKER_DEVICE_TYPES: frozenset[str] = frozenset({
    "airtag",
    "smarttag",
    "tile",
    "chipolo",
    "google find my tracker",
})


def _target(payload: dict[str, Any]) -> str:
    """A stable per-event key for the silence window, so repeated events
    about the same thing coalesce rather than each firing a push."""
    t = payload.get("type")
    if t in ("latency_spike", "loss_burst"):
        return str(payload.get("target_ip", "?"))
    if t == "rf_stir":
        return str(payload.get("location") or payload.get("bssid") or "?")
    if t == "roam":
        return str(payload.get("new_bssid", "?"))
    if t == "link_state":
        return str(payload.get("bssid") or payload.get("state", "?"))
    if t == "ble_device_seen":
        return str(payload.get("identifier", "?"))
    if t == "bonjour_service_seen":
        return str(payload.get("name", "?"))
    if t in ("lan_host_seen", "lan_host_dhcp_rotation"):
        return str(payload.get("mac", "?"))
    if t == "network_change":
        return str(payload.get("new_router_ip", "?"))
    if t == "insight":
        # Debounce per insight code so distinct insights/threats fire
        # independently within the silence window.
        return str(payload.get("code", "?"))
    return str(t)


class PushPolicy:
    """Decides, statefully, whether a wire payload should be forwarded and
    whether it warrants an audible APNs doorbell or a silent timeline sync."""

    def __init__(
        self,
        *,
        config: WatchdogConfig | None = None,
        push_types: frozenset[str] = DEFAULT_PUSH_TYPES,
        silent_types: frozenset[str] = SILENT_SYNC_TYPES,
        min_salience: str | None = None,
        familiarity: "FamiliarityStore | None" = None,
        warmup_s: float = DEFAULT_NETWORK_WARMUP_S,
        prefs: Any = None,
        scene_provider: Any = None,
    ) -> None:
        self._config = config or WatchdogConfig()
        self._push_types = push_types
        self._silent_types = silent_types
        self._familiarity = familiarity
        self._warmup_s = max(0.0, float(warmup_s))
        self._network_warmup_until: float = float("-inf")
        self._clock = SilenceClock(self._config.silence_window_s)
        self._audible_clock = SilenceClock(900)
        self._prefs = prefs
        self._scene_provider = scene_provider
        self._min_salience = (
            min_salience
            or os.environ.get("DITING_PUSH_MIN_SALIENCE")
            or LOW
        )

    def set_familiarity(self, store: "FamiliarityStore | None") -> None:
        self._familiarity = store

    def set_prefs(self, prefs: Any) -> None:
        self._prefs = prefs

    def is_silent(self, payload: dict[str, Any], now: float) -> bool:
        """True when a forwarded payload should sync silently (`X-Diting-Silent: 1`)
        rather than ringing an audible lock-screen APNs notification."""
        etype = payload.get("type")
        if etype in self._silent_types:
            return True
        if payload.get("at_launch"):
            return True
        if etype == "insight":
            code = str(payload.get("code") or "")
            sev = str(payload.get("severity") or "info").lower()
            if code in ("camera_session", "band_steering") or sev in ("info", "note"):
                return True
        if etype in ("latency_spike", "rf_stir") and self._prefs is None:
            # Calm-by-default: single-ping spikes and passive desk RF motion
            # sync to the timeline without ringing APNs unless opted into `all`.
            return True
        if etype == "lan_host_seen":
            if payload.get("salience") == LOW:
                return True
            if now < self._network_warmup_until:
                return True
            cur_scene = (
                str(self._scene_provider() or "home")
                if callable(self._scene_provider)
                else str(payload.get("scene") or "home")
            )
            if cur_scene != "home":
                return True
        if self._prefs is not None:
            cur_scene = (
                str(self._scene_provider() or "home")
                if callable(self._scene_provider)
                else str(payload.get("scene") or "home")
            )
            allows_fn = getattr(self._prefs, "allows_alert", None)
            if callable(allows_fn):
                allowed, coalesce_key = allows_fn(
                    payload,
                    surface="mobile",
                    scene=cur_scene,
                )
                if not allowed:
                    return True
                is_crit = (
                    etype == "insight"
                    and str(payload.get("severity") or "").lower() == "critical"
                )
                if not is_crit:
                    snap_fn = getattr(self._prefs, "snapshot", None)
                    if callable(snap_fn):
                        try:
                            self._audible_clock._window_s = max(
                                60, int(snap_fn().get("cooldown_s") or 900)
                            )
                        except Exception:
                            pass
                    if not self._audible_clock.should_fire(
                        str(etype), coalesce_key or _target(payload), now
                    ):
                        return True
        return False

    def should_push(self, payload: dict[str, Any], now: float) -> bool:
        etype = payload.get("type")
        if etype == "network_change" and self._warmup_s > 0:
            self._network_warmup_until = now + self._warmup_s
        if etype not in self._push_types:
            return False
        target = _target(payload)
        if self._familiarity is not None:
            if (
                self._familiarity.is_muted(f"alert:{etype}")
                or self._familiarity.is_muted(f"alert:{target}")
                or self._familiarity.is_muted(str(etype))
                or self._familiarity.is_muted(target)
            ):
                return False
        # Salience gate: drop below the minimum tier. A payload with no
        # `salience` field (no familiarity store, or an unscored type that
        # still made the push list) is a no-op pass-through — the gate only
        # suppresses on positive low-salience evidence.
        tier = payload.get("salience")
        if tier is not None and not meets_threshold(tier, self._min_salience):
            return False
        if (
            etype == "ble_device_seen"
            and tier == LOW
            and payload.get("familiarity") is None
            and not payload.get("name")
            and not payload.get("stable_id")
            and str(payload.get("device_type") or "").strip().lower()
            not in _TRACKER_DEVICE_TYPES
        ):
            # Anonymous rotating Continuity/CDP BLE beacons with no stable identity
            # stay local so dense offices do not flood thousands of envelopes/hour.
            return False
        if etype == "rf_stir" and not should_notify_stir(payload, self._config.stir_confidence):
            return False
        return self._clock.should_fire(etype, target, now)
