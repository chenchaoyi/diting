"""Desktop pairing state — the generated channel id + secretbox key.

Stored in a private JSON file (``~/.config/diting/diting-companion.json`` by
default, with legacy fallback to an existing ``./diting-companion.json`` in
CWD, and ``DITING_COMPANION_STATE`` to override). It holds a secret (the
channel key), so it is written atomically with ``0600`` permissions and
never committed; a public ``diting-companion.example.json`` ships instead.

The monotonic envelope sequence persists in a dedicated channel-scoped
sibling cursor file (``<state>.seq``) so advancing ``last_seq`` never
rewrites ``diting-companion.json`` and cannot clobber concurrent config
edits such as ``camera_enabled``.
"""

from __future__ import annotations

import fcntl
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..paths import atomic_write_text, resolve_user_file
from .protocol import auth, pairing
from .protocol.version import PROTOCOL_VERSION

KEY_BYTES = 32


def default_state_path() -> Path:
    return resolve_user_file(
        "diting-companion.json", env_var="DITING_COMPANION_STATE",
    )


def seq_path_for(state_path: Path) -> Path:
    """Dedicated sibling cursor path for ``state_path``."""
    if state_path.suffix:
        return state_path.with_suffix(".seq")
    return Path(f"{state_path}.seq")


def _seq_lock_path_for(seq_path: Path) -> Path:
    return Path(f"{seq_path}.lock")


def peers_path_for(state_path: Path) -> Path:
    """Dedicated channel-scoped sibling file for decrypted paired mobile peers."""
    if state_path.suffix:
        return state_path.with_suffix(".peers.json")
    return Path(f"{state_path}.peers.json")


def _peers_lock_path_for(peers_path: Path) -> Path:
    return Path(f"{peers_path}.lock")


_MAX_PAIRED_PEERS = 8


def _clean_peer_field(raw: object, *, max_len: int = 80) -> str | None:
    if not isinstance(raw, str):
        return None
    from ..sanitize import sanitize_text

    cleaned = sanitize_text(raw).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def load_paired_peers(
    channel: str,
    *,
    state_path: Path | None = None,
) -> list[dict]:
    """Return decrypted paired mobile peers for ``channel``, newest ``last_seen`` first."""
    base_path = state_path or default_state_path()
    pp = peers_path_for(base_path)
    if not pp.is_file():
        return []
    try:
        doc = json.loads(pp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(doc, dict) or doc.get("channel") != channel:
        return []
    raw_peers = doc.get("peers")
    if not isinstance(raw_peers, list):
        return []
    out: list[dict] = []
    for item in raw_peers:
        if not isinstance(item, dict):
            continue
        pid = _clean_peer_field(item.get("peer_id"), max_len=64)
        if not pid:
            continue
        out.append(
            {
                "peer_id": pid,
                "device_name": _clean_peer_field(item.get("device_name")),
                "device_model": _clean_peer_field(item.get("device_model")),
                "platform": _clean_peer_field(item.get("platform"), max_len=32),
                "os_version": _clean_peer_field(item.get("os_version"), max_len=32),
                "app_version": _clean_peer_field(item.get("app_version"), max_len=32),
                "first_seen": _clean_peer_field(item.get("first_seen"), max_len=48),
                "last_seen": _clean_peer_field(item.get("last_seen"), max_len=48),
            }
        )
    out.sort(key=lambda r: str(r.get("last_seen") or ""), reverse=True)
    return out[:_MAX_PAIRED_PEERS]


def record_paired_peer(
    channel: str,
    peer_info: dict,
    *,
    state_path: Path | None = None,
    now: datetime | None = None,
) -> dict | None:
    """Upsert a decrypted mobile peer identity in ``diting-companion.peers.json`` (0600)."""
    if not channel or not isinstance(peer_info, dict):
        return None
    base_path = state_path or default_state_path()
    if not base_path.exists():
        return None
    device_name = _clean_peer_field(peer_info.get("device_name"))
    device_model = _clean_peer_field(peer_info.get("device_model"))
    platform = _clean_peer_field(peer_info.get("platform"), max_len=32)
    os_version = _clean_peer_field(peer_info.get("os_version"), max_len=32)
    app_version = _clean_peer_field(peer_info.get("app_version"), max_len=32)
    peer_id = _clean_peer_field(peer_info.get("peer_id"), max_len=64)
    if not peer_id:
        fallback = "|".join(
            p for p in (platform or "", device_model or "", device_name or "") if p
        )
        if not fallback:
            return None
        peer_id = f"peer:{fallback[:48]}"

    ts_iso = (now or datetime.now().astimezone()).astimezone().isoformat()
    pp = peers_path_for(base_path)
    pp.parent.mkdir(parents=True, exist_ok=True)
    lp = _peers_lock_path_for(pp)
    lock_fd = os.open(os.fspath(lp), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            os.fchmod(lock_fd, 0o600)
        except OSError:
            pass
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        try:
            if not base_path.exists():
                return None
            existing = load_paired_peers(channel, state_path=base_path)
            by_id: dict[str, dict] = {
                str(item["peer_id"]): dict(item) for item in existing if item.get("peer_id")
            }
            prev = by_id.get(peer_id)
            updated = {
                "peer_id": peer_id,
                "device_name": device_name or (prev.get("device_name") if prev else None),
                "device_model": device_model or (prev.get("device_model") if prev else None),
                "platform": platform or (prev.get("platform") if prev else None),
                "os_version": os_version or (prev.get("os_version") if prev else None),
                "app_version": app_version or (prev.get("app_version") if prev else None),
                "first_seen": (
                    prev["first_seen"]
                    if prev and prev.get("first_seen")
                    else ts_iso
                ),
                "last_seen": ts_iso,
            }
            by_id[peer_id] = updated
            merged = sorted(
                by_id.values(),
                key=lambda r: str(r.get("last_seen") or ""),
                reverse=True,
            )[:_MAX_PAIRED_PEERS]
            atomic_write_text(
                pp,
                json.dumps(
                    {"channel": channel, "peers": merged},
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                mode=0o600,
            )
            return updated
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
    finally:
        os.close(lock_fd)


def _read_seq_cursor(seq_path: Path, channel: str) -> int:
    """Read persisted seq for ``channel`` from ``seq_path``, or 0 if absent/mismatched."""
    if not seq_path.exists():
        return 0
    try:
        data = json.loads(seq_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    if data.get("channel") != channel:
        return 0
    try:
        return max(0, int(data.get("last_seq", 0)))
    except (TypeError, ValueError):
        return 0


@dataclass(slots=True)
class PairingState:
    version: int
    channel: str
    key_b64: str
    relay_url: str
    fingerprint: str | None = None
    created: str | None = None
    last_seq: int = 0
    # Remote-camera capability, off by default. Enabled only via
    # `diting companion camera on` (which first proves the TCC grant in the
    # foreground). The daemon spawns the camera command loop only when true.
    camera_enabled: bool = False

    # ---------- construction ----------

    @classmethod
    def generate(cls, relay_url: str, *, fingerprint: str | None = None) -> "PairingState":
        return cls(
            version=PROTOCOL_VERSION,
            channel=secrets.token_urlsafe(18),
            key_b64=pairing.encode_key(secrets.token_bytes(KEY_BYTES)),
            relay_url=relay_url,
            fingerprint=fingerprint,
            created=datetime.now().astimezone().isoformat(),
            last_seq=0,
        )

    # ---------- derived ----------

    def key_bytes(self) -> bytes:
        return self.to_payload().key_bytes()

    def to_payload(self) -> pairing.PairingPayload:
        return pairing.PairingPayload(
            version=self.version,
            channel=self.channel,
            key_b64=self.key_b64,
            relay_url=self.relay_url,
            fingerprint=self.fingerprint,
        )

    def qr_uri(self) -> str:
        return pairing.encode_pairing(self.to_payload())

    def relay_token(self) -> str:
        return auth.derive_relay_token(self.key_bytes())

    # ---------- persistence ----------

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "channel": self.channel,
            "key_b64": self.key_b64,
            "relay_url": self.relay_url,
            "fingerprint": self.fingerprint,
            "created": self.created,
            "last_seq": self.last_seq,
            "camera_enabled": self.camera_enabled,
        }

    def save(self, path: Path | None = None) -> Path:
        path = path or default_state_path()
        atomic_write_text(
            path,
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n",
            mode=0o600,
        )
        return path

    def persist_seq(
        self,
        path: Path | None = None,
        *,
        min_seq: int | None = None,
    ) -> int:
        """Persist the monotonic sequence cursor in the sibling ``.seq`` file
        once per batch without rewriting ``diting-companion.json`` or
        resurrecting ``.seq`` when ``path`` has been unpaired on disk."""
        state_path = path or default_state_path()
        if not state_path.exists():
            return self.last_seq
        sp = seq_path_for(state_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        lock_path = _seq_lock_path_for(sp)
        lock_fd = os.open(
            os.fspath(lock_path),
            os.O_RDWR | os.O_CREAT,
            0o600,
        )
        try:
            try:
                os.fchmod(lock_fd, 0o600)
            except OSError:
                pass
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                if not state_path.exists():
                    return self.last_seq
                disk_seq = _read_seq_cursor(sp, self.channel)
                target = max(
                    self.last_seq,
                    disk_seq,
                    int(min_seq) if min_seq is not None else 0,
                )
                self.last_seq = target
                if target > disk_seq or not sp.exists():
                    atomic_write_text(
                        sp,
                        json.dumps(
                            {"channel": self.channel, "last_seq": target},
                            ensure_ascii=False,
                        ) + "\n",
                        mode=0o600,
                    )
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
        return self.last_seq

    def next_seq(self, path: Path | None = None) -> int:
        """Advance + persist the monotonic sequence in the sibling ``.seq``
        cursor without rewriting ``diting-companion.json``."""
        state_path = path or default_state_path()
        sp = seq_path_for(state_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        lock_path = _seq_lock_path_for(sp)
        lock_fd = os.open(
            os.fspath(lock_path),
            os.O_RDWR | os.O_CREAT,
            0o600,
        )
        try:
            try:
                os.fchmod(lock_fd, 0o600)
            except OSError:
                pass
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                disk_seq = _read_seq_cursor(sp, self.channel)
                self.last_seq = max(self.last_seq, disk_seq) + 1
                atomic_write_text(
                    sp,
                    json.dumps(
                        {"channel": self.channel, "last_seq": self.last_seq},
                        ensure_ascii=False,
                    ) + "\n",
                    mode=0o600,
                )
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
        return self.last_seq


def load_state(path: Path | None = None) -> PairingState | None:
    """Load pairing state, or None if not paired. Malformed state raises."""
    path = path or default_state_path()
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("companion state must be a JSON object")
    channel = data["channel"]
    json_seq = int(data.get("last_seq", 0))
    cursor_seq = _read_seq_cursor(seq_path_for(path), channel)
    return PairingState(
        version=data["version"],
        channel=channel,
        key_b64=data["key_b64"],
        relay_url=data["relay_url"],
        fingerprint=data.get("fingerprint"),
        created=data.get("created"),
        last_seq=max(json_seq, cursor_seq),
        camera_enabled=bool(data.get("camera_enabled", False)),
    )


def clear_state(path: Path | None = None) -> bool:
    """Remove the pairing-state file and its sibling ``.seq`` and ``.peers.json`` files.
    Returns True if the state file existed."""
    path = path or default_state_path()
    existed = False
    if path.exists():
        path.unlink()
        existed = True
    sp = seq_path_for(path)
    pp = peers_path_for(path)
    for extra in (sp, _seq_lock_path_for(sp), pp, _peers_lock_path_for(pp)):
        try:
            if extra.exists():
                extra.unlink()
        except OSError:
            pass
    return existed


def render_qr(data: str) -> str:
    """Render ``data`` as a compact half-block QR for the terminal."""
    import io

    import segno

    buf = io.StringIO()
    segno.make(data, error="m").terminal(buf, compact=True)
    return buf.getvalue()
