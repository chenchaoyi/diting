"""Familiarity / baseline store — the foundation of the event-design's
"valuable change" intelligence.

Every entity diting observes (BLE device, Wi-Fi AP, LAN host, Bonjour
service) is recorded under a STABLE identity — never a spoofable name —
so the live path can tell an UNFAMILIAR newcomer apart from the user's
habitual ambient environment. A seen event is classified as
``first_time`` / ``occasional`` / ``habitual`` / ``returning`` against the
entity's history BEFORE the current sighting is folded in.

Phase 1 only produces + persists the signal; nothing yet ranks or routes
on it (that is Phases 2–3). The store is process-scoped, persisted to a
git-ignored JSON file, bounded (capped + aged out), and reads fail-soft
(a corrupt record is skipped, never raised) — mirroring ``ReportStore``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .paths import atomic_write_text, resolve_user_file

# Classification thresholds (fixed defaults; a later phase makes these
# scene-tunable).
_HABITUAL_DAYS = 3  # seen on >= this many distinct days -> habitual
_RETURNING_GAP_DAYS = 7  # was habitual, absent > this, now back -> returning

# Bounds so the store can't grow without limit.
_MAX_ENTITIES = 5000
_MAX_BLE_ENTITIES = 1200
_AGE_OUT_DAYS = 30
_TRANSIENT_BLE_AGE_OUT_DAYS = 3

# Rotating Continuity/CDP/Nearby, AP radio telemetry, mutating frame-counter,
# and reserved/test company IDs whose raw `manufacturer_hex` is NOT a stable
# per-device key — fall back to `service_data_id`, `(vendor_id, name)`, or
# coarse vendor group (`ble:vg:<vendor>`).
_COMPANY_APPLE = 0x004C
_COMPANY_MICROSOFT = 0x0006
_COMPANY_SAMSUNG = 0x0075
_COMPANY_GOOGLE = 0x00E0
_COMPANY_ARUBA = 0x011B
_COMPANY_SONY = 0x012D
_COMPANY_HUAWEI = 0x027D
_COMPANY_XIAOMI = 0x038F
_COMPANY_OPPO = 0x079A
_COMPANY_HONOR = 0x09C6
_COMPANY_RESERVED_TEST = 0xFFFF
_ROTATING_MFG_VENDORS: frozenset[int] = frozenset({
    _COMPANY_APPLE,
    _COMPANY_MICROSOFT,
    _COMPANY_SAMSUNG,
    _COMPANY_GOOGLE,
    _COMPANY_ARUBA,
    _COMPANY_SONY,
    _COMPANY_HUAWEI,
    _COMPANY_XIAOMI,
    _COMPANY_OPPO,
    _COMPANY_HONOR,
    _COMPANY_RESERVED_TEST,
})
_PAYLOAD_KEY_MIN_HEXLEN = 8


def _is_non_identifying_mfg_hex(mfg: str) -> bool:
    """Return True when `mfg` is malformed, constant/sparse-zero, or carries a
    rotating Continuity/CDP/telemetry/test little-endian company ID prefix."""
    try:
        blob = bytes.fromhex(mfg)
    except ValueError:
        return True
    if len(blob) < 4:
        return True
    body = blob[2:]
    if len(set(body)) <= 1:
        return True
    if len(body) >= 6 and sum(1 for b in body if b != 0) <= 1:
        return True
    le_cid = blob[0] | (blob[1] << 8)
    return le_cid in _ROTATING_MFG_VENDORS


def _is_stale_raw_ble_key(key: str) -> bool:
    """Return True if `key` is a persisted raw `ble:<hex>` key whose payload is
    now recognized as rotating/non-identifying bloat."""
    if not key.startswith("ble:"):
        return False
    ident = key[4:]
    if ident.startswith(("ruuvi:", "ibeacon:", "sd:", "vn:", "vg:")):
        return False
    if len(ident) < _PAYLOAD_KEY_MIN_HEXLEN or (len(ident) % 2) != 0:
        return False
    try:
        bytes.fromhex(ident)
    except ValueError:
        return False
    return _is_non_identifying_mfg_hex(ident)

FIRST_TIME = "first_time"
OCCASIONAL = "occasional"
HABITUAL = "habitual"
RETURNING = "returning"


def default_store_path() -> Path:
    """Default on-disk location for the familiarity store.

    ``~/.config/diting/diting-familiarity.json`` (with legacy fallback to an
    existing ``./diting-familiarity.json`` in CWD), overridable via
    ``DITING_FAMILIARITY_STORE``. The file holds real BSSIDs / MACs /
    BLE payloads, so it is written with ``0600`` permissions and git-ignored."""
    return resolve_user_file(
        "diting-familiarity.json", env_var="DITING_FAMILIARITY_STORE",
    )


def default_salt_path(store_path: Path | None = None) -> Path:
    """Path to the local 32-byte HMAC salt for privacy-safe ``stable_id``.

    Respects ``DITING_STABLE_ID_SALT``; otherwise lives alongside the
    familiarity store (``diting-salt``) with ``0600`` permissions so tests
    using a temp ``FamiliarityStore`` stay completely isolated.
    """
    override = os.environ.get("DITING_STABLE_ID_SALT")
    if override:
        return Path(override).expanduser()
    if store_path is not None:
        return Path(store_path).parent / "diting-salt"
    return resolve_user_file(
        "diting-salt",
        env_var="DITING_STABLE_ID_SALT",
        legacy_cwd_fallback=False,
    )


def load_or_create_salt(path: Path | None = None) -> bytes:
    """Load or lazily generate a 32-byte local HMAC salt (0600)."""
    target = path if path is not None else default_salt_path()
    try:
        raw = target.read_text(encoding="utf-8").strip()
        if raw:
            return bytes.fromhex(raw)
    except (OSError, ValueError):
        pass
    salt = secrets.token_bytes(32)
    try:
        atomic_write_text(target, salt.hex() + "\n", mode=0o600)
    except OSError:
        pass
    return salt


def stable_id_for_key(key: str | None, *, salt: bytes) -> str | None:
    """Derive a privacy-safe, deterministic, truncated HMAC ``stable_id``
    from a ``familiarity_key`` (e.g. ``ble:0157a1b2c3d4`` -> ``sid:ble:<16hex>``).

    Never embeds raw MACs, BSSIDs, or manufacturer payloads, while keeping
    identical physical devices linkable across offline JSONL logs on the
    same host.
    """
    if not key:
        return None
    kind = key.split(":", 1)[0] if ":" in key else "entity"
    digest = hmac.new(salt, key.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return f"sid:{kind}:{digest}"


def _static_mfg_identity(
    vendor_id: int | None,
    manufacturer_hex: str | None,
) -> str | None:
    """Extract a static per-device sub-identity from dynamic telemetry frames.

    Prevents live sensor counters (Ruuvi temp/seq, iBeacon) from producing a
    brand-new familiarity key on every advertisement while letting real
    iBeacons and RuuviTags track reliably across sessions.
    """
    if not isinstance(manufacturer_hex, str) or not manufacturer_hex:
        return None
    try:
        blob = bytes.fromhex(manufacturer_hex)
    except ValueError:
        return None
    # Ruuvi Format 5 (CID 0x0499, format 0x05): static 6-byte MAC at bytes 20..26.
    if vendor_id == 0x0499 and len(blob) >= 26 and blob[2] == 0x05:
        mac = ":".join(f"{b:02x}" for b in blob[20:26])
        return f"ruuvi:{mac}"
    # Apple iBeacon (CID 0x004C, TLV 0x02 len 0x15): static UUID + major + minor.
    if vendor_id == _COMPANY_APPLE and len(blob) >= 25:
        i = 2
        while i + 1 < len(blob):
            st, ln = blob[i], blob[i + 1]
            start, end = i + 2, i + 2 + ln
            if end > len(blob):
                break
            if st == 0x02 and ln == 0x15:
                u = blob[start : start + 16].hex()
                major = (blob[start + 16] << 8) | blob[start + 17]
                minor = (blob[start + 18] << 8) | blob[start + 19]
                return f"ibeacon:{u}:{major}:{minor}"
            i = end
    return None


def familiarity_key(
    kind: str,
    *,
    manufacturer_hex: str | None = None,
    vendor_id: int | None = None,
    name: str | None = None,
    service_data_id: str | None = None,
    vendor: str | None = None,
    bssid: str | None = None,
    mac: str | None = None,
    service: str | None = None,
) -> str | None:
    """A stable, authoritative identity key for an entity, or ``None`` when
    no stable identity exists (caller should then skip familiarity).

    NEVER uses a user-controllable display name as the key. The BLE ladder,
    strongest identity first:

      1. Static decoded manufacturer sub-identity (Ruuvi MAC, iBeacon
         UUID+major+minor) — immune to live sensor counter churn.
      2. ``ble:<manufacturer_hex>`` — the manufacturer payload (the per-device
         token the payload-fusion uses), non-Apple only.
      3. ``ble:sd:<service_data_id>`` — static service-data identity (e.g.
         MiBeacon MAC, Google FMDN EID).
      4. ``ble:vn:<vendor_id>/<name>`` — the (company-id, name) fallback.
      5. ``ble:vg:<vendor>`` — a coarse vendor GROUP, the last resort when a
         device was confidently attributed to a manufacturer (via OUI / SIG
         company-id / member-UUID / service-data UUID — all authoritative) but
         carries none of the above per-device tokens. It folds that vendor's
         payload-less, rotating devices into one ambient group rather than
         leaving them unclassified; it is recurrence grouping, not a per-device
         or trust claim (and never emitted as ``stable_id``).

    Never the rotating UUID.
    """
    if kind == "ble":
        mfg = manufacturer_hex if isinstance(manufacturer_hex, str) else None
        sd_id = service_data_id if isinstance(service_data_id, str) else None
        name_str = name if isinstance(name, str) else None
        vendor_str = vendor if isinstance(vendor, str) else None
        static_sub = _static_mfg_identity(vendor_id, mfg)
        if static_sub:
            return f"ble:{static_sub}"
        if (
            vendor_id not in _ROTATING_MFG_VENDORS
            and mfg
            and len(mfg) >= _PAYLOAD_KEY_MIN_HEXLEN
            and not _is_non_identifying_mfg_hex(mfg)
        ):
            return f"ble:{mfg}"
        if sd_id:
            return f"ble:sd:{sd_id}"
        if name_str:
            from .ble import is_ephemeral_token_name
            if not is_ephemeral_token_name(name_str):
                return f"ble:vn:{vendor_id}/{name_str}"
        if vendor_id != _COMPANY_APPLE and vendor_str:
            return f"ble:vg:{vendor_str}"
        return None
    if kind == "ap":
        return f"ap:{bssid.lower()}" if isinstance(bssid, str) and bssid else None
    if kind == "lan":
        return f"lan:{mac.lower()}" if isinstance(mac, str) and mac else None
    if kind == "bonjour":
        return f"bonjour:{service}" if isinstance(service, str) and service else None
    return None


VALID_TRUST_STATES: frozenset[str] = frozenset(
    {"confirmed", "unconfirmed", "suspicious"}
)


@dataclass
class _Record:
    kind: str
    first_seen_ever: str
    last_seen: str
    total_sightings: int = 0
    days: set[str] = field(default_factory=set)
    dwell_ewma_s: float | None = None
    trusted: bool = False
    muted_until: str | None = None
    alias: str | None = None
    trust_state: str | None = None
    label: str | None = None
    device_class: str | None = None
    last_ip: str | None = None
    scenes_seen: set[str] = field(default_factory=set)
    last_ssid: str | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": self.kind,
            "first_seen_ever": self.first_seen_ever,
            "last_seen": self.last_seen,
            "total_sightings": self.total_sightings,
            "days": sorted(self.days),
            "dwell_ewma_s": self.dwell_ewma_s,
        }
        if self.trusted:
            out["trusted"] = True
        if self.muted_until is not None:
            out["muted_until"] = self.muted_until
        if self.alias:
            out["alias"] = self.alias
        if self.trust_state in VALID_TRUST_STATES:
            out["trust_state"] = self.trust_state
        if self.label:
            out["label"] = self.label
        if self.device_class:
            out["device_class"] = self.device_class
        if self.last_ip:
            out["last_ip"] = self.last_ip
        if self.scenes_seen:
            out["scenes_seen"] = sorted(self.scenes_seen)
        if self.last_ssid:
            out["last_ssid"] = self.last_ssid
        return out

    @classmethod
    def from_json(cls, o: dict[str, Any]) -> "_Record":
        raw_days = o.get("days")
        days = (
            {d for d in raw_days if isinstance(d, str)}
            if isinstance(raw_days, list)
            else set()
        )
        raw_dwell = o.get("dwell_ewma_s")
        dwell_val: float | None = None
        if raw_dwell is not None and not isinstance(raw_dwell, bool):
            try:
                parsed_dwell = float(raw_dwell)
                if math.isfinite(parsed_dwell) and parsed_dwell >= 0:
                    dwell_val = parsed_dwell
            except (TypeError, ValueError):
                dwell_val = None
        raw_alias = o.get("alias")
        alias = (
            raw_alias.strip()
            if isinstance(raw_alias, str) and raw_alias.strip()
            else None
        )
        raw_state = o.get("trust_state")
        trust_state = (
            raw_state
            if isinstance(raw_state, str) and raw_state in VALID_TRUST_STATES
            else None
        )
        trusted = bool(o.get("trusted", False)) or trust_state == "confirmed"
        raw_scenes = o.get("scenes_seen")
        scenes_seen = (
            {s.strip() for s in raw_scenes if isinstance(s, str) and s.strip()}
            if isinstance(raw_scenes, list)
            else set()
        )
        return cls(
            kind=str(o["kind"]),
            first_seen_ever=str(o["first_seen_ever"]),
            last_seen=str(o["last_seen"]),
            total_sightings=int(o.get("total_sightings", 0)),
            days=days,
            dwell_ewma_s=dwell_val,
            trusted=trusted,
            muted_until=(
                str(o["muted_until"])
                if isinstance(o.get("muted_until"), str) and o.get("muted_until")
                else None
            ),
            alias=alias,
            trust_state=trust_state,
            label=(
                o["label"].strip()
                if isinstance(o.get("label"), str) and o["label"].strip()
                else None
            ),
            device_class=(
                o["device_class"].strip()
                if isinstance(o.get("device_class"), str) and o["device_class"].strip()
                else None
            ),
            last_ip=(
                o["last_ip"].strip()
                if isinstance(o.get("last_ip"), str) and o["last_ip"].strip()
                else None
            ),
            scenes_seen=scenes_seen,
            last_ssid=(
                o["last_ssid"].strip()
                if isinstance(o.get("last_ssid"), str) and o["last_ssid"].strip()
                else None
            ),
        )


def _classify(rec: _Record | None, now: datetime) -> str:
    """Familiarity class from the record state BEFORE this sighting."""
    if rec is None:
        return FIRST_TIME
    if rec.trusted:
        return HABITUAL
    was_habitual = len(rec.days) >= _HABITUAL_DAYS
    if was_habitual:
        last = _parse(rec.last_seen)
        if last is not None and (now - last) > timedelta(days=_RETURNING_GAP_DAYS):
            return RETURNING
        return HABITUAL
    return OCCASIONAL


def _aware(dt: datetime) -> datetime:
    """Normalize to offset-aware LOCAL time — the repo-wide convention
    ``event_log._iso`` documents. Producers are mixed (BLE/Bonjour/LAN
    stamp aware UTC, the Wi-Fi connection snapshot stamps naive
    ``datetime.now()``), so normalizing both naive and aware values to
    local time prevents TypeError comparisons AND ensures calendar-day
    bucketing (``now.date().isoformat()``) is consistent in local time."""
    return dt.astimezone()


def _parse(ts: str) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(ts))
    except (ValueError, OverflowError, OSError):
        return None


class FamiliarityStore:
    """Persistent per-entity familiarity record. Inject ``path`` for tests."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._records: dict[str, _Record] = {}
        self._dirty: bool = False
        self._dirty_meta_keys: set[str] = set()
        self._deleted_keys: set[str] = set()
        self._loaded_mtime_ns: int | None = None
        self._salt: bytes | None = None
        self._load()

    def stable_id_for(self, key: str | None) -> str | None:
        """Compute the local salted truncated HMAC ``stable_id`` for ``key``."""
        if not key:
            return None
        with self._lock:
            if self._salt is None:
                self._salt = load_or_create_salt(default_salt_path(self._path))
            salt = self._salt
        return stable_id_for_key(key, salt=salt)

    # ---- read (fail-soft) ----

    def _load(self) -> None:
        if not self._path.exists():
            self._loaded_mtime_ns = None
            return
        try:
            st = self._path.stat()
            raw = json.loads(self._path.read_text("utf-8"))
        except (OSError, ValueError):
            return  # corrupt/unreadable file → start empty, never raise
        self._loaded_mtime_ns = st.st_mtime_ns
        if not isinstance(raw, dict):
            return
        for key, obj in raw.items():
            if not isinstance(obj, dict):
                continue
            try:
                self._records[key] = _Record.from_json(obj)
            except (KeyError, TypeError, ValueError):
                continue  # skip the corrupt record, keep the rest
        before_n = len(self._records)
        self._prune_legacy_ble_unlocked()
        if len(self._records) != before_n:
            self._dirty = True

    def reload_if_changed(self) -> bool:
        """Merge newer peer-process mutations (aliases, trust states, mutes)
        from disk when ``self._path``'s mtime changed since last load/flush."""
        try:
            if not self._path.exists():
                return False
            cur_mtime = self._path.stat().st_mtime_ns
        except OSError:
            return False
        if cur_mtime == self._loaded_mtime_ns:
            return False
        with self._io_lock:
            with self._lock:
                return self._merge_from_disk_unlocked()

    def _merge_from_disk_unlocked(self) -> bool:
        if not self._path.exists():
            return False
        try:
            st = self._path.stat()
            if st.st_mtime_ns == self._loaded_mtime_ns:
                return False
            raw = json.loads(self._path.read_text("utf-8"))
        except (OSError, ValueError):
            return False
        self._loaded_mtime_ns = st.st_mtime_ns
        if not isinstance(raw, dict):
            return False
        for key, obj in raw.items():
            if key in self._deleted_keys or not isinstance(obj, dict):
                continue
            try:
                disk_rec = _Record.from_json(obj)
            except (KeyError, TypeError, ValueError):
                continue
            cur = self._records.get(key)
            if cur is None:
                self._records[key] = disk_rec
                continue
            cur.days.update(disk_rec.days)
            cur.total_sightings = max(cur.total_sightings, disk_rec.total_sightings)
            d_first = _parse(disk_rec.first_seen_ever)
            c_first = _parse(cur.first_seen_ever)
            if d_first is not None and (c_first is None or d_first < c_first):
                cur.first_seen_ever = disk_rec.first_seen_ever
            d_last = _parse(disk_rec.last_seen)
            c_last = _parse(cur.last_seen)
            if d_last is not None and (c_last is None or d_last > c_last):
                cur.last_seen = disk_rec.last_seen
            if cur.dwell_ewma_s is None and disk_rec.dwell_ewma_s is not None:
                cur.dwell_ewma_s = disk_rec.dwell_ewma_s
            if key not in self._dirty_meta_keys:
                cur.alias = disk_rec.alias
                cur.trust_state = disk_rec.trust_state
                cur.trusted = disk_rec.trusted
                cur.muted_until = disk_rec.muted_until
            if not cur.label and disk_rec.label:
                cur.label = disk_rec.label
            if not cur.device_class and disk_rec.device_class:
                cur.device_class = disk_rec.device_class
            if not cur.last_ip and disk_rec.last_ip:
                cur.last_ip = disk_rec.last_ip
            cur.scenes_seen.update(disk_rec.scenes_seen)
            if not cur.last_ssid and disk_rec.last_ssid:
                cur.last_ssid = disk_rec.last_ssid
        # Self-heal legacy rotating BLE raw-hex records on load so in-memory
        # entity counts and the next flush compact any bloated store.
        before_n = len(self._records)
        self._prune_legacy_ble_unlocked()
        if len(self._records) != before_n:
            self._dirty = True
        return True

    def _prune_legacy_ble_unlocked(self) -> None:
        drop = [
            k
            for k, r in self._records.items()
            if _is_stale_raw_ble_key(k)
            and not r.trusted
            and not r.alias
            and r.trust_state not in VALID_TRUST_STATES
            and not r.muted_until
        ]
        for k in drop:
            self._records.pop(k, None)

    # ---- observe ----

    def observe_seen(
        self, key: str | None, kind: str, now: datetime
    ) -> str | None:
        """Classify ``key`` against its prior history, then fold this sighting
        in. Returns the familiarity class, or ``None`` when ``key`` is None
        (no stable identity — caller omits the field)."""
        if key is None:
            return None
        now = _aware(now)
        with self._lock:
            rec = self._records.get(key)
            cls = _classify(rec, now)
            day = now.date().isoformat()
            ts = now.isoformat()
            if rec is None:
                self._records[key] = _Record(
                    kind=kind, first_seen_ever=ts, last_seen=ts,
                    total_sightings=1, days={day},
                )
            else:
                rec.last_seen = ts
                rec.total_sightings += 1
                rec.days.add(day)
            self._dirty = True
            return cls

    def enrich_lan_host(
        self,
        key: str | None,
        *,
        label: str | None = None,
        device_class: str | None = None,
        ip: str | None = None,
        scene: str | None = None,
        ssid: str | None = None,
    ) -> None:
        """Attach non-spoofed context (hostname/Bonjour, class, IP, active scene)
        to an observed LAN familiarity record for weekly report readability."""
        if not key:
            return
        with self._lock:
            rec = self._records.get(key)
            if rec is None:
                return
            changed = False
            clean_label = label.strip() if isinstance(label, str) and label.strip() else None
            if clean_label and clean_label != "—" and rec.label != clean_label:
                rec.label = clean_label
                changed = True
            clean_cls = (
                device_class.strip()
                if isinstance(device_class, str) and device_class.strip()
                else None
            )
            if clean_cls and rec.device_class != clean_cls:
                rec.device_class = clean_cls
                changed = True
            clean_ip = ip.strip() if isinstance(ip, str) and ip.strip() else None
            if clean_ip and rec.last_ip != clean_ip:
                rec.last_ip = clean_ip
                changed = True
            clean_scene = (
                scene.strip()
                if isinstance(scene, str) and scene.strip()
                else None
            )
            if clean_scene and clean_scene not in rec.scenes_seen:
                rec.scenes_seen.add(clean_scene)
                changed = True
            clean_ssid = (
                ssid.strip()
                if isinstance(ssid, str) and ssid.strip()
                else None
            )
            if clean_ssid and rec.last_ssid != clean_ssid:
                rec.last_ssid = clean_ssid
                changed = True
            if changed:
                self._dirty = True

    def observe_left(self, key: str | None, dwell_s: float) -> None:
        """Fold an observed dwell (seen→left span) into the entity's EWMA."""
        if (
            key is None
            or isinstance(dwell_s, bool)
            or not isinstance(dwell_s, (int, float))
            or not math.isfinite(dwell_s)
            or dwell_s < 0
        ):
            return
        with self._lock:
            rec = self._records.get(key)
            if rec is None:
                return
            rec.dwell_ewma_s = (
                dwell_s if rec.dwell_ewma_s is None
                else 0.3 * dwell_s + 0.7 * rec.dwell_ewma_s
            )
            self._dirty = True

    # ---- user feedback (trust / mute) ----

    def _resolve_key_unlocked(self, key: str) -> str:
        """Resolve an opaque HMAC ``sid:...`` (or ``ble:sid:...``) handle back to
        its underlying authoritative familiarity key in ``_records`` when known."""
        if key in self._records:
            return key
        sid_target: str | None = None
        if key.startswith("sid:"):
            sid_target = key
        elif key.startswith("ble:sid:"):
            sid_target = key[4:]
        if sid_target is not None:
            if self._salt is None:
                self._salt = load_or_create_salt(default_salt_path(self._path))
            salt = self._salt
            for candidate in self._records:
                if stable_id_for_key(candidate, salt=salt) == sid_target:
                    return candidate
        return key

    def mark_trusted(
        self,
        key: str,
        *,
        kind: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Mark ``key`` as user-trusted so future sightings classify as ``habitual``."""
        if not key:
            return
        now = _aware(now) if now is not None else datetime.now().astimezone()
        ts = now.isoformat()
        day = now.date().isoformat()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            self._dirty_meta_keys.add(resolved)
            self._deleted_keys.discard(resolved)
            rec = self._records.get(resolved)
            if rec is None:
                inferred_kind = kind or (resolved.split(":", 1)[0] if ":" in resolved else "entity")
                self._records[resolved] = _Record(
                    kind=inferred_kind,
                    first_seen_ever=ts,
                    last_seen=ts,
                    total_sightings=1,
                    days={day},
                    trusted=True,
                )
            else:
                rec.trusted = True
                rec.last_seen = ts
                rec.days.add(day)

    def is_trusted(self, key: str | None) -> bool:
        if not key:
            return False
        self.reload_if_changed()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            rec = self._records.get(resolved)
            return bool(rec and (rec.trusted or rec.trust_state == "confirmed"))

    def set_alias(
        self,
        key: str,
        alias: str | None,
        *,
        kind: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Persist or clear a human-readable alias for ``key``."""
        if not key:
            return
        clean = alias.strip()[:64] if isinstance(alias, str) and alias.strip() else None
        now = _aware(now) if now is not None else datetime.now().astimezone()
        ts = now.isoformat()
        day = now.date().isoformat()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            self._dirty_meta_keys.add(resolved)
            self._deleted_keys.discard(resolved)
            rec = self._records.get(resolved)
            if rec is None:
                if clean is None:
                    return
                inferred_kind = kind or (resolved.split(":", 1)[0] if ":" in resolved else "entity")
                self._records[resolved] = _Record(
                    kind=inferred_kind,
                    first_seen_ever=ts,
                    last_seen=ts,
                    total_sightings=0,
                    days={day},
                    alias=clean,
                )
            else:
                rec.alias = clean
                rec.last_seen = ts

    def alias_for(self, key: str | None) -> str | None:
        if not key:
            return None
        self.reload_if_changed()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            rec = self._records.get(resolved)
            return rec.alias if rec and rec.alias else None

    def set_trust_state(
        self,
        key: str,
        state: str,
        *,
        kind: str | None = None,
        now: datetime | None = None,
    ) -> str:
        """Persist tri-state trust (``confirmed`` / ``unconfirmed`` / ``suspicious``)."""
        if not key or state not in VALID_TRUST_STATES:
            raise ValueError(f"invalid trust state: {state!r}")
        now = _aware(now) if now is not None else datetime.now().astimezone()
        ts = now.isoformat()
        day = now.date().isoformat()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            self._dirty_meta_keys.add(resolved)
            self._deleted_keys.discard(resolved)
            rec = self._records.get(resolved)
            if rec is None:
                inferred_kind = kind or (resolved.split(":", 1)[0] if ":" in resolved else "entity")
                self._records[resolved] = _Record(
                    kind=inferred_kind,
                    first_seen_ever=ts,
                    last_seen=ts,
                    total_sightings=0,
                    days={day},
                    trusted=(state == "confirmed"),
                    trust_state=state,
                )
            else:
                rec.trust_state = state
                rec.trusted = state == "confirmed"
                rec.last_seen = ts
        return state

    def trust_state_for(self, key: str | None) -> str:
        """Return ``confirmed`` / ``suspicious`` / ``unconfirmed`` for ``key``."""
        if not key:
            return "unconfirmed"
        self.reload_if_changed()
        with self._lock:
            resolved = self._resolve_key_unlocked(key)
            rec = self._records.get(resolved)
            if rec is None:
                return "unconfirmed"
            if rec.trust_state in VALID_TRUST_STATES:
                return rec.trust_state
            if rec.trusted:
                return "confirmed"
            return "unconfirmed"

    def mute(
        self,
        key_or_code: str,
        *,
        duration_s: float = 86400.0,
        now: datetime | None = None,
    ) -> None:
        """Silence notifications for ``key_or_code`` for ``duration_s`` seconds."""
        if not key_or_code or duration_s <= 0:
            return
        now = _aware(now) if now is not None else datetime.now().astimezone()
        until = (now + timedelta(seconds=duration_s)).isoformat()
        ts = now.isoformat()
        with self._lock:
            self._dirty_meta_keys.add(key_or_code)
            self._deleted_keys.discard(key_or_code)
            rec = self._records.get(key_or_code)
            if rec is None:
                self._records[key_or_code] = _Record(
                    kind="mute",
                    first_seen_ever=ts,
                    last_seen=ts,
                    total_sightings=0,
                    days=set(),
                    muted_until=until,
                )
            else:
                rec.muted_until = until
                rec.last_seen = ts

    def unmute(self, key_or_code: str) -> bool:
        """Clear any active mute window for ``key_or_code``.

        Returns True if an active mute was cleared.
        """
        if not key_or_code:
            return False
        with self._lock:
            rec = self._records.get(key_or_code)
            if rec is None or not rec.muted_until:
                return False
            self._dirty_meta_keys.add(key_or_code)
            if rec.kind == "mute" and not rec.trusted and rec.total_sightings == 0:
                del self._records[key_or_code]
                self._deleted_keys.add(key_or_code)
            else:
                rec.muted_until = None
            return True

    def is_muted(
        self,
        key_or_code: str | None,
        *,
        now: datetime | None = None,
    ) -> bool:
        if not key_or_code:
            return False
        self.reload_if_changed()
        with self._lock:
            rec = self._records.get(key_or_code)
            if rec is None or not rec.muted_until:
                return False
            muted_until = rec.muted_until
        until = _parse(muted_until)
        if until is None:
            return False
        now = _aware(now) if now is not None else datetime.now().astimezone()
        return now < until

    # ---- persist (bounded, cross-process safe) ----

    def flush(self, now: datetime | None = None) -> None:
        import fcntl

        explicit_now = now is not None
        now = _aware(now) if now is not None else datetime.now().astimezone()
        with self._io_lock:
            with self._lock:
                disk_changed = False
                if self._path.exists():
                    try:
                        disk_changed = self._path.stat().st_mtime_ns != self._loaded_mtime_ns
                    except OSError:
                        disk_changed = False
                if (
                    not explicit_now
                    and not self._dirty
                    and not self._dirty_meta_keys
                    and not self._deleted_keys
                    and not disk_changed
                    and (not self._records or self._path.exists())
                ):
                    return
            lock_fd = None
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                lock_path = self._path.with_name(self._path.name + ".lock")
                raw_fd = os.open(
                    str(lock_path),
                    os.O_CREAT | os.O_RDWR,
                    0o600,
                )
                try:
                    os.fchmod(raw_fd, 0o600)
                except OSError:
                    pass
                lock_fd = os.fdopen(raw_fd, "a+", encoding="utf-8")
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX)
            except OSError:
                if lock_fd is not None:
                    try:
                        lock_fd.close()
                    except OSError:
                        pass
                lock_fd = None
            try:
                with self._lock:
                    self._merge_from_disk_unlocked()
                    self._prune(now)
                    payload_text = json.dumps(
                        {k: r.to_json() for k, r in self._records.items()},
                        ensure_ascii=False,
                    )
                atomic_write_text(
                    self._path,
                    payload_text,
                    mode=0o600,
                )
                with self._lock:
                    try:
                        self._loaded_mtime_ns = self._path.stat().st_mtime_ns
                    except OSError:
                        pass
                    self._dirty = False
                    self._dirty_meta_keys.clear()
                    self._deleted_keys.clear()
            except OSError:
                pass  # best-effort persistence; never crash the monitor
            finally:
                if lock_fd is not None:
                    try:
                        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        lock_fd.close()
                    except OSError:
                        pass

    def _prune(self, now: datetime) -> None:
        with self._lock:
            def _is_pinned(rec: _Record) -> bool:
                if rec.trusted or rec.alias or rec.trust_state in VALID_TRUST_STATES:
                    return True
                if rec.muted_until:
                    until = _parse(rec.muted_until)
                    if until is not None and until > now:
                        return True
                return False

            # Purge legacy rotating/non-identifying raw-hex BLE records first.
            self._prune_legacy_ble_unlocked()

            # Age out stale entities, preserving trusted + actively muted rows.
            # Transient single-day BLE passers-by (`<=1 day, <=2 sightings`)
            # age out after 3 days instead of 30 days to prevent street bloat.
            epoch0 = datetime(1970, 1, 1, tzinfo=timezone.utc)
            cutoff = now - timedelta(days=_AGE_OUT_DAYS)
            transient_ble_cutoff = now - timedelta(days=_TRANSIENT_BLE_AGE_OUT_DAYS)

            def _is_live(key: str, rec: _Record) -> bool:
                if _is_pinned(rec):
                    return True
                last = _parse(rec.last_seen) or epoch0
                if (
                    rec.kind == "ble"
                    and not key.startswith("ble:vg:")
                    and len(rec.days) <= 1
                    and rec.total_sightings <= 2
                ):
                    return last >= transient_ble_cutoff
                return last >= cutoff

            live = {
                k: r for k, r in self._records.items()
                if _is_live(k, r)
            }
            # Per-kind BLE quota so noisy RF streets never evict LAN/AP/Bonjour.
            unpinned_ble = [
                (k, r)
                for k, r in live.items()
                if r.kind == "ble" and not _is_pinned(r)
            ]
            if len(unpinned_ble) > _MAX_BLE_ENTITIES:
                unpinned_ble.sort(
                    key=lambda kv: _parse(kv[1].last_seen) or epoch0,
                    reverse=True,
                )
                for drop_k, _ in unpinned_ble[_MAX_BLE_ENTITIES:]:
                    live.pop(drop_k, None)

            if len(live) > _MAX_ENTITIES:
                pinned = {k: r for k, r in live.items() if _is_pinned(r)}
                unpinned = [
                    (k, r) for k, r in live.items() if k not in pinned
                ]
                unpinned.sort(
                    key=lambda kv: _parse(kv[1].last_seen) or epoch0,
                    reverse=True,
                )
                cap = max(0, _MAX_ENTITIES - len(pinned))
                live = {**pinned, **dict(unpinned[:cap])}
            self._records = live

    # ---- introspection (tests / future phases) ----

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    def record(self, key: str) -> _Record | None:
        with self._lock:
            return self._records.get(key)

    def classify(
        self, key: str | None, now: datetime | None = None,
    ) -> str:
        """Read-only familiarity tier lookup for ``key`` without mutating counts."""
        if not isinstance(key, str) or not key:
            return "unknown"
        ts = _aware(now) if now is not None else datetime.now(timezone.utc)
        with self._lock:
            rec = self._records.get(key)
            return _classify(rec, ts)
