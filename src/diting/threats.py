"""Threat engine — Phase 3 of the event-design deepening.

The defensive-security tier. Where the insight engine surfaces *operational*
changes, this watches the same enriched stream for *hostile* ones and emits
`critical`-severity `insight` events (the threat tier):

- ``evil_twin``    — the user lands on the same SSID via a different-vendor AP
                     (OUI mismatch under one network name → impersonation).
- ``deauth_storm`` — a tight burst of disassociations (forced-disconnect
                     pattern; inferred from link state, not 802.11 frames).
- ``follows_you``  — an unfamiliar BLE device present across ≥2 location epochs
                     (a ``network_change`` advances the epoch).

Every detector keys on authoritative, hard-to-spoof signals — BSSID,
OUI/vendor, disassociation timing, the rotation-folded device identity — never a
user-controllable name (the SSID is precisely what an attacker forges).

Like the insight engine it is hermetic + bounded: feed it the wire payloads via
:meth:`observe`, pull fired threats via :meth:`collect` with an injected
``now``. It never raises, ignores its own ``insight`` output, and debounces each
threat per (code, target). It does NOT emit — the TUI drains it on the same
timer that drains the insight engine.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
from typing import Any

from .events import InsightEvent
from .insights import _parse_ts

# Defaults (scene-tunable in a later phase).
_STORM_WINDOW_S = 90      # tight window for a deauth-style burst
_STORM_MIN = 4
_FOLLOWS_MIN_LOCATIONS = 2
_COOLDOWN_S = 300
_MAX_TRACKED_DEVICES = 4096

_UNFAMILIAR = frozenset({"first_time", "occasional"})
_TRACKER_TYPES = frozenset({
    "airtag",
    "smarttag",
    "tile",
    "chipolo",
    "google find my tracker",
})


def _security_rank(security: object) -> int | None:
    """Coarse cipher strength: open(0) < WEP(1) < WPA(2) < WPA2(3) < WPA3(4).

    Reads the CoreWLAN security string (e.g. "WPA2 Personal",
    "WPA2/WPA3 Personal", "None"). Returns None for an unrecognised /
    non-string value so the caller skips the comparison rather than guessing.
    A transitional "WPA2/WPA3" ranks at its STRONGEST present mode.
    """
    if not isinstance(security, str):
        return None
    s = security.lower()
    if "wpa3" in s or "owe" in s:
        return 4
    if "wpa2" in s:
        return 3
    if "wpa" in s:
        return 2
    if "enterprise" in s or "personal" in s:
        return 3
    if "wep" in s:
        return 1
    if "none" in s or "open" in s or s.strip() == "":
        return 0
    return None


class ThreatEngine:
    """Stateful defensive-security detector over the recent event stream."""

    def __init__(
        self,
        *,
        storm_window_s: int = _STORM_WINDOW_S,
        storm_min: int = _STORM_MIN,
        follows_min_locations: int = _FOLLOWS_MIN_LOCATIONS,
        cooldown_s: int = _COOLDOWN_S,
        familiarity: Any = None,
    ) -> None:
        self._storm_window_s = storm_window_s
        self._storm_min = storm_min
        self._follows_min_locations = follows_min_locations
        self._cooldown_s = cooldown_s
        self._familiarity = familiarity
        # evil_twin: vendors seen per SSID this session + a point-in-time queue.
        self._ssid_vendors: dict[str, set[str]] = {}
        self._pending: list[tuple[str, str, dict[str, Any], str]] = []
        # security_downgrade: the strongest cipher seen per SSID this session
        # — ssid -> (rank, security string, last_bssid) — the baseline a later
        # weaker association is judged against.
        self._ssid_security: dict[str, tuple[int, str, str | None]] = {}
        # deauth_storm: disassociation timestamps (bounded).
        self._disassoc: deque[datetime] = deque(maxlen=1024)
        # follows_you: location epoch + the epochs each unfamiliar device spans.
        self._epoch = 0
        self._epoch_places: dict[int, dict[str, str]] = {}
        self._current_scene: str = "home"
        self._device_epochs: dict[str, set[int]] = {}
        self._device_meta: dict[str, dict[str, str]] = {}
        self._follows_alerted_count: dict[str, int] = {}
        self._last_fired: dict[tuple[str, str], datetime] = {}

    def _record_epoch_place(
        self,
        *,
        ssid: Any = None,
        scene: Any = None,
        ts: Any = None,
    ) -> None:
        if isinstance(scene, str) and scene.strip():
            self._current_scene = scene.strip()
        cur = self._epoch_places.get(self._epoch) or {}
        if isinstance(ssid, str) and ssid.strip():
            cur["ssid"] = ssid.strip()
        if self._current_scene and "scene" not in cur:
            cur["scene"] = self._current_scene
        if isinstance(ts, str) and ts.strip() and "ts" not in cur:
            cur["ts"] = ts.strip()
        if cur:
            self._epoch_places[self._epoch] = cur
            if len(self._epoch_places) > 64:
                oldest_ep = min(self._epoch_places)
                if oldest_ep != self._epoch:
                    self._epoch_places.pop(oldest_ep, None)

    # ---------- ingest ----------

    def observe(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        etype = payload.get("type")
        if etype == "insight":
            return
        if etype == "session_meta":
            self._record_epoch_place(
                ssid=payload.get("ssid"),
                scene=payload.get("scene"),
                ts=payload.get("ts"),
            )
            return
        if etype == "link_state":
            state = payload.get("state")
            if state == "associated":
                self._record_epoch_place(
                    ssid=payload.get("ssid"),
                    ts=payload.get("ts"),
                )
                self._note_association(
                    payload.get("ssid"), payload.get("bssid"),
                    payload.get("vendor"),
                )
                qual = payload.get("quality") if isinstance(payload.get("quality"), dict) else {}
                self._note_security(
                    payload.get("ssid"),
                    payload.get("security"),
                    bssid=payload.get("bssid"),
                    channel=payload.get("channel") or qual.get("channel"),
                )
            elif state == "disassociated":
                ts = _parse_ts(payload)
                if ts is not None:
                    self._disassoc.append(ts)
        elif etype == "roam":
            roam_ssid = payload.get("new_ssid") or payload.get("ssid")
            self._record_epoch_place(ssid=roam_ssid, ts=payload.get("ts"))
            self._note_association(
                roam_ssid,
                payload.get("new_bssid"),
                payload.get("new_vendor"),
            )
            self._note_security(
                roam_ssid,
                payload.get("security"),
                bssid=payload.get("new_bssid"),
                channel=payload.get("new_channel"),
            )
        elif etype == "network_change":
            # Guard against VPN-only router flips on the exact same physical
            # AP (same SSID + BSSID) or no-op router transitions, which would
            # otherwise advance the location epoch and trigger false follows_you.
            prev_ip = payload.get("previous_router_ip")
            new_ip = payload.get("new_router_ip")
            prev_ssid = payload.get("previous_ssid")
            new_ssid = payload.get("new_ssid")
            prev_bssid = payload.get("previous_bssid")
            new_bssid = payload.get("new_bssid")
            same_router = prev_ip is not None and new_ip is not None and prev_ip == new_ip
            same_ap = (
                bool(prev_ssid)
                and prev_ssid == new_ssid
                and bool(prev_bssid)
                and prev_bssid == new_bssid
            )
            if not same_router and not same_ap:
                if prev_ssid and self._epoch not in self._epoch_places:
                    self._record_epoch_place(ssid=prev_ssid, ts=payload.get("ts"))
                self._epoch += 1
                self._record_epoch_place(ssid=new_ssid, ts=payload.get("ts"))
        elif etype == "ble_device_seen":
            self._observe_ble_sighting(payload)

    def _is_trusted_key(self, key: str | None) -> bool:
        if not key or self._familiarity is None:
            return False
        trust_fn = getattr(self._familiarity, "trust_state_for", None) or getattr(
            self._familiarity, "trust_state", None
        )
        if callable(trust_fn):
            try:
                return trust_fn(key) == "confirmed"
            except Exception:
                return False
        return False

    def _observe_ble_sighting(self, payload: dict[str, Any]) -> None:
        if payload.get("connected"):
            return
        fam = payload.get("familiarity")
        raw_dtype = payload.get("device_type")
        dtype = raw_dtype.strip().lower() if isinstance(raw_dtype, str) else ""
        is_unfamiliar = fam in _UNFAMILIAR
        is_untrusted_tracker = (
            dtype in _TRACKER_TYPES and fam not in ("habitual", "returning")
        )
        if is_unfamiliar or is_untrusted_tracker:
            tkey = payload.get("trust_key")
            if isinstance(tkey, str) and (
                self._is_trusted_key(tkey)
                or (tkey.startswith("ble:") and self._is_trusted_key(tkey))
            ):
                return
            ident = payload.get("stable_id") or payload.get("identifier")
            if isinstance(ident, str) and ident and not ident.startswith(("ble:vg:", "ble:vn:")):
                ble_key = ident if ident.startswith("ble:") else f"ble:{ident}"
                if self._is_trusted_key(ble_key) or self._is_trusted_key(ident):
                    return
                self._track_device(ident, payload)

    def observe_active_ble(self, payloads: Any) -> None:
        """Record currently-active BLE devices in the current location epoch
        (invoked by live consumers after a genuine ``network_change`` so a
        continuously carried tracker that never TTL-expired still trips
        ``follows_you`` across locations)."""
        if not payloads:
            return
        for payload in payloads:
            if isinstance(payload, dict):
                self._observe_ble_sighting(payload)

    def _note_association(
        self, ssid: Any, bssid: Any, vendor: Any,
    ) -> None:
        # evil_twin keys on the OUI-derived vendor, never the SSID-as-trust.
        # A None vendor (unknown OUI) can't be compared, so it can't fire.
        if (
            not isinstance(ssid, str)
            or not ssid.strip()
            or not isinstance(vendor, str)
            or not vendor.strip()
        ):
            return
        seen = self._ssid_vendors.setdefault(ssid, set())
        bssid_str = bssid.strip().lower() if isinstance(bssid, str) and bssid.strip() else None
        is_confirmed_ap = bool(
            bssid_str
            and (
                self._is_trusted_key(f"ap:{bssid_str}")
                or self._is_trusted_key(f"lan:{bssid_str}")
                or self._is_trusted_key(bssid_str)
            )
        )
        if seen and vendor not in seen and not is_confirmed_ap:
            self._pending.append((
                "evil_twin", "critical",
                {
                    "ssid": ssid,
                    "known_vendor": sorted(seen)[0],
                    "new_vendor": vendor,
                    "bssid": bssid,
                },
                ssid,  # cooldown target
            ))
        seen.add(vendor)

    def _note_security(
        self,
        ssid: Any,
        security: Any,
        *,
        bssid: Any = None,
        channel: Any = None,
    ) -> None:
        if not isinstance(ssid, str) or not ssid.strip():
            return
        rank = _security_rank(security)
        if rank is None:
            return
        norm_bssid = bssid.strip().lower() if isinstance(bssid, str) and bssid.strip() else None
        baseline = self._ssid_security.get(ssid)
        if baseline is not None and rank < baseline[0]:
            base_rank, base_sec, base_bssid = baseline
            # Exempt benign dual-band consumer router roams from 5/6 GHz
            # WPA3/WPA2-WPA3 Personal down to 2.4 GHz (ch 1..14) WPA2 Personal
            # on a different radio BSSID (IoT compatibility band). Same-BSSID
            # drops, Enterprise->Personal drops, or any drop below WPA2 still fire.
            is_24ghz = isinstance(channel, int) and 1 <= channel <= 14
            is_benign_dualband_personal = (
                is_24ghz
                and norm_bssid is not None
                and base_bssid is not None
                and norm_bssid != base_bssid
                and base_rank == 4
                and rank == 3
                and "enterprise" not in base_sec.lower()
                and "enterprise" not in str(security).lower()
            )
            if not is_benign_dualband_personal:
                self._pending.append((
                    "security_downgrade", "critical",
                    {"ssid": ssid, "was": base_sec, "now": security},
                    ssid,  # cooldown target
                ))
        if baseline is None or rank > baseline[0]:
            self._ssid_security[ssid] = (rank, str(security), norm_bssid)

    def _track_device(
        self, ident: str, payload: dict[str, Any] | None = None,
    ) -> None:
        epochs = self._device_epochs.pop(ident, None)
        if epochs is None:
            if len(self._device_epochs) >= _MAX_TRACKED_DEVICES:
                # Bound the map — drop the least-recently-seen identifier and
                # its cooldown/alert bookkeeping so memory stays bounded.
                oldest = next(iter(self._device_epochs))
                self._device_epochs.pop(oldest, None)
                self._device_meta.pop(oldest, None)
                self._follows_alerted_count.pop(oldest, None)
                self._last_fired.pop(("follows_you", oldest), None)
            epochs = set()
        epochs.add(self._epoch)
        # Re-insert at tail so active devices are LRU-refreshed.
        self._device_epochs[ident] = epochs
        if payload:
            meta = self._device_meta.setdefault(ident, {})
            for field in ("name", "vendor", "device_type"):
                val = payload.get(field)
                if isinstance(val, str) and val.strip():
                    meta[field] = val.strip()
            tkey = payload.get("trust_key")
            if (
                isinstance(tkey, str)
                and tkey.startswith(("ble:", "sid:ble:"))
                and not tkey.startswith(("ble:vg:", "ble:vn:", "ble:sid:"))
            ):
                meta["trust_key"] = tkey
            elif (
                isinstance(ident, str)
                and ident.startswith(("ble:", "sid:ble:"))
                and not ident.startswith(("ble:vg:", "ble:vn:", "ble:sid:"))
            ):
                meta["trust_key"] = ident

    # ---------- evaluate ----------

    def collect(self, now: datetime) -> list[InsightEvent]:
        out: list[InsightEvent] = []

        # evil_twin — point-in-time threats queued during observe.
        pending, self._pending = self._pending, []
        for code, severity, detail, target in pending:
            self._maybe(out, now, code, severity, detail, target)

        # deauth_storm — tight-window disassociation burst.
        cutoff = now - timedelta(seconds=self._storm_window_s)
        while self._disassoc and self._disassoc[0] < cutoff:
            self._disassoc.popleft()
        if len(self._disassoc) >= self._storm_min:
            self._maybe(out, now, "deauth_storm", "critical", {
                "count": len(self._disassoc),
                "window_s": self._storm_window_s,
            }, "")

        # follows_you — an unfamiliar device across ≥N location epochs.
        # Only alert when the device is observed in the CURRENT epoch AND has
        # gained at least one new location since the last alert (stops perpetual
        # 5-minute alert storms after a device leaves).
        for ident, epochs in self._device_epochs.items():
            if (
                self._epoch in epochs
                and len(epochs) >= self._follows_min_locations
                and len(epochs) > self._follows_alerted_count.get(ident, 0)
            ):
                before = len(out)
                detail: dict[str, Any] = {
                    "identifier": ident,
                    "locations": len(epochs),
                }
                meta = self._device_meta.get(ident)
                if meta:
                    for field in ("name", "vendor", "device_type", "trust_key"):
                        if field in meta:
                            detail[field] = meta[field]
                places = [
                    dict(self._epoch_places[ep])
                    for ep in sorted(epochs)
                    if ep in self._epoch_places
                ]
                if places:
                    detail["places"] = places
                self._maybe(out, now, "follows_you", "critical", detail, ident)
                if len(out) > before:
                    self._follows_alerted_count[ident] = len(epochs)

        # Prune expired cooldown entries to keep `_last_fired` bounded.
        if len(self._last_fired) > _MAX_TRACKED_DEVICES:
            exp = now - timedelta(seconds=self._cooldown_s)
            self._last_fired = {
                k: ts for k, ts in self._last_fired.items() if ts > exp
            }

        return out

    # ---------- internals ----------

    def _maybe(
        self,
        out: list[InsightEvent],
        now: datetime,
        code: str,
        severity: str,
        detail: dict[str, Any],
        target: str,
    ) -> None:
        key = (code, target)
        last = self._last_fired.get(key)
        if last is not None and (now - last) < timedelta(seconds=self._cooldown_s):
            return
        self._last_fired[key] = now
        out.append(InsightEvent(
            timestamp=now, code=code, severity=severity, detail=detail,
        ))
