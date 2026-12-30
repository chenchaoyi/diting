"""CompanionSink — the join point.

Given a wire payload dict (the exact dict the JSONL writer emits), decide
push-worthiness (PushPolicy), seal it under the channel key (crypto), and
enqueue it on the relay client. ``offer`` is cheap and non-blocking so it
is safe to call from the TUI / monitor event loop; a separate periodic
``flush`` (driven by the wiring layer) drains the queue to the relay.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .crypto import open_command, seal_event, seal_media
from .protocol.apns import coarse_category
from .protocol.errors import ProtocolError
from .push_policy import PushPolicy
from .push_summary import push_summary
from .relay_client import RelayClient
from .protocol.events_schema import LOCAL_ONLY_FIELDS as _LOCAL_ONLY_FIELDS
from .state import PairingState, _read_seq_cursor, load_state, seq_path_for

PUSH_PRIVACY_ENV = "DITING_COMPANION_PUSH_PRIVACY"
PUSH_PRIVACY_OPAQUE = "opaque"
PUSH_PRIVACY_SUMMARY = "summary"


def push_privacy_mode() -> str:
    """Resolve push doorbell privacy mode from ``DITING_COMPANION_PUSH_PRIVACY``.

    Defaults to ``opaque`` (content-free coarse category doorbell — no SSID,
    BSSID, IP, or device name ever transits the relay or APNs in cleartext).
    Set ``DITING_COMPANION_PUSH_PRIVACY=summary`` to opt into cleartext
    one-line summaries on the doorbell notification.
    """
    raw = os.environ.get(PUSH_PRIVACY_ENV, "").strip().lower()
    if raw == PUSH_PRIVACY_SUMMARY:
        return PUSH_PRIVACY_SUMMARY
    return PUSH_PRIVACY_OPAQUE


class CompanionSink:
    def __init__(
        self,
        state: PairingState,
        client: RelayClient,
        policy: PushPolicy,
        *,
        state_path: Path | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        push_privacy: str | None = None,
    ) -> None:
        self._state = state
        self._client = client
        self._policy = policy
        self._state_path = state_path
        self._monotonic = monotonic
        self._push_privacy = push_privacy
        self._key = state.key_bytes()
        self._lock = threading.Lock()
        self._unpaired = False
        self._state_mtime_ns: int | None = None
        initial_seq = max(0, int(state.last_seq))
        if state_path is not None:
            try:
                self._state_mtime_ns = state_path.stat().st_mtime_ns
                initial_seq = max(
                    initial_seq,
                    _read_seq_cursor(seq_path_for(state_path), state.channel),
                )
            except OSError:
                self._state_mtime_ns = None
        state.last_seq = initial_seq
        self._seq_cursor = initial_seq
        self._persisted_seq = initial_seq
        # Media rides its own in-memory sequence, NOT the persisted event
        # `last_seq`: media is ephemeral (delete-on-read) so it needs no
        # durable cursor, and sharing the event cursor would make the phone's
        # event pull see false gaps whenever a frame consumed a number.
        self._media_seq = 0

    @property
    def client(self) -> RelayClient:
        return self._client

    @property
    def channel(self) -> str:
        return self._state.channel

    @property
    def camera_enabled(self) -> bool:
        return self._state.camera_enabled

    def _sync_state_from_disk(self) -> None:
        """Re-check pairing state on disk (cheap stat mtime check) to reflect
        live ``camera_enabled`` toggles or external unpair / re-pair."""
        path = self._state_path
        if path is None:
            return
        should_close = False
        with self._lock:
            try:
                mtime_ns = path.stat().st_mtime_ns
            except OSError:
                # State file removed (unpaired externally) → mark unpaired & turn camera off.
                self._state_mtime_ns = None
                self._state.camera_enabled = False
                self._unpaired = True
                should_close = True
            else:
                if mtime_ns != self._state_mtime_ns:
                    try:
                        reloaded = load_state(path)
                    except (OSError, ValueError, KeyError, TypeError):
                        # Concurrent rewrite / partial file: retry on next tick.
                        return
                    self._state_mtime_ns = mtime_ns
                    if reloaded is None or reloaded.channel != self._state.channel:
                        self._state.camera_enabled = False
                        self._unpaired = True
                        should_close = True
                    else:
                        self._state.camera_enabled = reloaded.camera_enabled
        if should_close:
            self.close()

    def mark_unpaired(self) -> None:
        """Mark this sink unpaired (e.g. after WS `unpair` or 401/403) and
        immediately halt outbound relay flushes."""
        with self._lock:
            self._unpaired = True
            self._state.camera_enabled = False
        self.close()

    def is_unpaired(self) -> bool:
        """True if this sink's pairing was revoked (HTTP 401/403) or removed /
        replaced on disk by an external ``diting companion unpair`` / ``pair``."""
        if self._unpaired or self._client.auth_rejected:
            return True
        self._sync_state_from_disk()
        return self._unpaired or self._client.auth_rejected

    def refresh_camera_enabled(self) -> bool:
        """Re-check ``camera_enabled`` on disk (via cheap stat mtime check) so
        ``diting companion camera on/off`` from another terminal takes effect
        live in a running TUI or headless capture daemon."""
        self._sync_state_from_disk()
        return self._state.camera_enabled

    def _effective_push_privacy(self) -> str:
        if self._push_privacy is not None:
            return self._push_privacy
        return push_privacy_mode()

    # ---------- remote-camera control/media plane ----------
    # Command/media ride the same channel key + monotonic seq cursor as
    # events, but are a separate plane: they never go through offer()/the
    # event log. The key stays encapsulated here.

    def drain_commands(self) -> list[dict[str, Any]]:
        """Pull + open the pending phone→desktop camera commands. Envelopes
        that fail authentication (tamper / wrong key) are dropped, never
        surfaced."""
        if self.is_unpaired():
            return []
        out: list[dict[str, Any]] = []
        for env in self._client.poll_commands():
            try:
                out.append(open_command(self._key, env))
            except ProtocolError:
                pass
        return out

    def send_frame(self, frame: dict[str, Any]) -> int:
        """Seal one still frame under the channel key on the media sequence
        and POST it to the ephemeral media route. Returns the HTTP status."""
        with self._lock:
            self._media_seq += 1
            seq = self._media_seq
        envelope = seal_media(
            self._key,
            channel=self._state.channel,
            seq=seq,
            ts=datetime.now().astimezone().isoformat(),
            frame=frame,
        )
        return self._client.post_media(envelope)

    def _enqueue_payload(
        self, payload: dict[str, Any], *, silent: bool = False,
    ) -> None:
        if any(k in payload for k in _LOCAL_ONLY_FIELDS):
            payload = {
                k: v for k, v in payload.items() if k not in _LOCAL_ONLY_FIELDS
            }
        if silent:
            category = None
            summary = None
            critical = False
        else:
            category = coarse_category(payload.get("type", ""))
            summary = (
                push_summary(payload)
                if self._effective_push_privacy() == PUSH_PRIVACY_SUMMARY
                else None
            )
            critical = (
                payload.get("type") == "insight"
                and payload.get("severity") == "critical"
            )
        # Hold _lock across in-memory seq allocation + seal_event() + enqueue()
        # so concurrent callers (UI/event loop + camera audit thread) enqueue
        # strictly in monotonic seq order with zero synchronous fsync() on the
        # UI thread; `.seq` is persisted once per `flush()` batch.
        with self._lock:
            if self._unpaired or self._client.auth_rejected:
                return
            self._seq_cursor += 1
            seq = self._seq_cursor
            self._state.last_seq = seq
            envelope = seal_event(
                self._key,
                channel=self._state.channel,
                seq=seq,
                ts=datetime.now().astimezone().isoformat(),
                payload=payload,
            )
            self._client.enqueue(
                envelope,
                category=category,
                summary=summary,
                silent=silent,
                critical=critical,
            )

    def set_familiarity(self, store: Any) -> None:
        self._policy.set_familiarity(store)

    def offer(self, payload: dict[str, Any]) -> bool:
        """Consider one wire payload for forwarding. Returns True if it was
        sealed and enqueued, False if the policy declined it."""
        if self.is_unpaired():
            return False
        now = self._monotonic()
        if not self._policy.should_push(payload, now):
            return False
        self._enqueue_payload(payload, silent=self._policy.is_silent(payload, now))
        return True

    def offer_audit(self, payload: dict[str, Any]) -> bool:
        """Seal and enqueue an audit event (e.g. ``camera_session`` start/stop)
        directly without silence-window throttling, so paired start/stop events
        within seconds are never dropped."""
        if self.is_unpaired():
            return False
        self._enqueue_payload(payload)
        return True

    def offer_silent(self, payload: dict[str, Any]) -> bool:
        """Seal and enqueue a sync-only event (e.g. ``lan_snapshot``) without
        firing an APNs doorbell notification."""
        if self.is_unpaired():
            return False
        self._enqueue_payload(payload, silent=True)
        return True

    def persist_seq(self) -> None:
        """Persist the highest allocated in-memory ``seq`` to the sibling
        ``.seq`` file once per batch (no-op when clean, unpaired, or stateless)."""
        path = self._state_path
        if path is None:
            return
        with self._lock:
            if self._unpaired or self._client.auth_rejected:
                return
            target = self._seq_cursor
            if target <= self._persisted_seq:
                return
        if not path.exists():
            self._sync_state_from_disk()
            return
        try:
            persisted = self._state.persist_seq(path, min_seq=target)
        except OSError:
            return
        with self._lock:
            if persisted > self._persisted_seq:
                self._persisted_seq = persisted
            if persisted > self._seq_cursor:
                self._seq_cursor = persisted

    def close(self) -> None:
        """Persist any dirty in-memory seq (unless unpaired) and stop flushes."""
        self.persist_seq()
        self._client.close()

    def flush(
        self,
        max_batch: int | None = None,
        *,
        deadline_s: float | None = None,
    ):
        self.persist_seq()
        return self._client.flush(max_batch, deadline_s=deadline_s)
