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
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .crypto import open_command, seal_event, seal_media
from .protocol.apns import coarse_category
from .protocol.errors import ProtocolError
from .protocol.events_schema import LOCAL_ONLY_FIELDS as _LOCAL_ONLY_FIELDS
from .push_policy import PushPolicy
from .push_summary import push_summary
from .relay_client import RelayClient
from .state import PairingState, _read_seq_cursor, load_state, seq_path_for

PUSH_PRIVACY_ENV = "DITING_COMPANION_PUSH_PRIVACY"
PUSH_PRIVACY_OPAQUE = "opaque"
PUSH_PRIVACY_SUMMARY = "summary"


def push_privacy_mode() -> str:
    """Resolve push doorbell privacy mode from ``DITING_COMPANION_PUSH_PRIVACY``."""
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
        self._media_seq = 0
        self._ws_bridge: Any = None
        self._ws_commands: deque[dict[str, Any]] = deque(maxlen=64)
        self._seen_cmd_ids: deque[str] = deque(maxlen=128)
        self._last_http_cmd_poll_mono: float = 0.0

    @property
    def client(self) -> RelayClient:
        return self._client

    @property
    def channel(self) -> str:
        return self._state.channel

    @property
    def camera_enabled(self) -> bool:
        return self._state.camera_enabled

    def attach_ws_bridge(self, bridge: Any) -> None:
        """Attach (or clear with ``None``) a :class:`WsSessionBridge` for
        direct WebSocket media streaming and command ingestion."""
        with self._lock:
            self._ws_bridge = bridge

    def _accept_command_unlocked(self, cmd: dict[str, Any]) -> bool:
        """Deduplicate dual-sent WebSocket + HTTP commands carrying the same ``cmd_id``."""
        raw_id = cmd.get("cmd_id")
        if isinstance(raw_id, str):
            cid = raw_id.strip()
            if cid:
                if cid in self._seen_cmd_ids:
                    return False
                self._seen_cmd_ids.append(cid)
        return True

    def ingest_ws_command(self, envelope: Any) -> bool:
        """Unseal a sealed command envelope received directly over WebSocket
        and queue it in memory so ``drain_commands()`` applies it immediately
        without requiring a cold HTTP `/command` GET."""
        if not isinstance(envelope, dict) or self.is_unpaired():
            return False
        try:
            cmd = open_command(self._key, envelope)
        except ProtocolError:
            return False
        with self._lock:
            if not self._accept_command_unlocked(cmd):
                return False
            self._ws_commands.append(cmd)
        return True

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
                self._state_mtime_ns = None
                self._state.camera_enabled = False
                self._unpaired = True
                should_close = True
            else:
                if mtime_ns != self._state_mtime_ns:
                    try:
                        reloaded = load_state(path)
                    except (OSError, ValueError, KeyError, TypeError):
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
            self._ws_commands.clear()
            self._seen_cmd_ids.clear()
        self.close()

    def is_unpaired(self) -> bool:
        if self._unpaired or self._client.auth_rejected:
            return True
        self._sync_state_from_disk()
        return self._unpaired or self._client.auth_rejected

    def refresh_camera_enabled(self) -> bool:
        self._sync_state_from_disk()
        return self._state.camera_enabled

    def _effective_push_privacy(self) -> str:
        if self._push_privacy is not None:
            return self._push_privacy
        return push_privacy_mode()

    # ---------- remote-camera control/media plane ----------

    def poll_http_commands(self) -> int:
        """Poll HTTP `/command` outside the WS dispatch path, unseal valid
        commands, deduplicate by ``cmd_id``, and enqueue new items into memory."""
        if self.is_unpaired():
            return 0
        envs = self._client.poll_commands()
        if not envs:
            return 0
        decoded: list[dict[str, Any]] = []
        for env in envs:
            try:
                decoded.append(open_command(self._key, env))
            except ProtocolError:
                pass
        if not decoded:
            return 0
        added = 0
        with self._lock:
            self._last_http_cmd_poll_mono = self._monotonic()
            for cmd in decoded:
                if self._accept_command_unlocked(cmd):
                    self._ws_commands.append(cmd)
                    added += 1
        return added

    def drain_commands(self, *, ws_only: bool = False) -> list[dict[str, Any]]:
        """Return pending phone→desktop commands from in-memory WebSocket
        delivery (and, unless ``ws_only`` is True, the HTTP `/command` queue)."""
        if self.is_unpaired():
            return []
        out: list[dict[str, Any]] = []
        now_m = self._monotonic()
        with self._lock:
            while self._ws_commands:
                out.append(self._ws_commands.popleft())
            if ws_only:
                return out
            bridge = self._ws_bridge
            ws_live = bool(bridge is not None and getattr(bridge, "is_connected", False))
            should_poll_http = (
                not out
                if not ws_live
                else (not out and (now_m - self._last_http_cmd_poll_mono) >= 2.5)
            )
            if should_poll_http:
                self._last_http_cmd_poll_mono = now_m
        if should_poll_http:
            decoded: list[dict[str, Any]] = []
            for env in self._client.poll_commands():
                try:
                    decoded.append(open_command(self._key, env))
                except ProtocolError:
                    pass
            if decoded:
                with self._lock:
                    for cmd in decoded:
                        if self._accept_command_unlocked(cmd):
                            out.append(cmd)
        return out

    def _seed_media_bg(self, envelope: dict[str, Any]) -> None:
        try:
            self._client.post_media(envelope)
        except Exception:
            pass

    def send_frame(self, frame: dict[str, Any]) -> int:
        """Seal one still frame under the channel key and transmit it directly
        over the active WebSocket session when connected (awaiting TLS socket
        drain so upload latency drives closed-loop ABR), falling back to
        Keep-Alive HTTP `/media` on stall or disconnect."""
        with self._lock:
            self._media_seq += 1
            seq = self._media_seq
            bridge = self._ws_bridge
        envelope = seal_media(
            self._key,
            channel=self._state.channel,
            seq=seq,
            ts=datetime.now().astimezone().isoformat(),
            frame=frame,
        )
        if bridge is not None:
            send_fn = getattr(bridge, "send_json", None)
            if callable(send_fn):
                try:
                    try:
                        sent = send_fn(
                            {"kind": "media", "envelope": envelope},
                            replace_kind="media",
                            wait_timeout=5.0,
                        )
                    except TypeError:
                        sent = send_fn(
                            {"kind": "media", "envelope": envelope},
                            replace_kind="media",
                        )
                    if sent:
                        if seq <= 2 and getattr(
                            self._client, "uses_default_transport", False,
                        ):
                            threading.Thread(
                                target=self._seed_media_bg,
                                args=(envelope,),
                                daemon=True,
                            ).start()
                        return 200
                except Exception:
                    pass
        return self._client.post_media(envelope)

    def _enqueue_payload(
        self,
        payload: dict[str, Any],
        *,
        silent: bool = False,
        priority: bool = False,
    ) -> None:
        if any(k in payload for k in _LOCAL_ONLY_FIELDS):
            payload = {
                k: v for k, v in payload.items() if k not in _LOCAL_ONLY_FIELDS
            }
        etype = str(payload.get("type") or "")
        # Only fast-fail control acknowledgements jump ahead of queued discovery
        # envelopes so regular monotonic `seq` events never reorder or create
        # receiver sequence gaps.
        is_priority = priority or (etype == "command_ack")
        coalesce_key = None
        if silent:
            category = None
            summary = None
            critical = False
        else:
            category = coarse_category(etype)
            summary = (
                push_summary(payload)
                if self._effective_push_privacy() == PUSH_PRIVACY_SUMMARY
                else None
            )
            critical = (
                etype == "insight"
                and payload.get("severity") == "critical"
            )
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
            try:
                self._client.enqueue(
                    envelope,
                    category=category,
                    summary=summary,
                    silent=silent,
                    critical=critical,
                    priority=is_priority,
                    coalesce_key=coalesce_key,
                )
            except TypeError:
                # Backward-compat for test-double RelayClient subclasses without priority kwargs.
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
        if self.is_unpaired():
            return False
        now = self._monotonic()
        if not self._policy.should_push(payload, now):
            return False
        self._enqueue_payload(payload, silent=self._policy.is_silent(payload, now))
        return True

    def offer_audit(self, payload: dict[str, Any]) -> bool:
        if self.is_unpaired():
            return False
        # Self-initiated audit events (e.g. `camera_session` start/stop) record
        # into the encrypted timeline silently without ringing APNs doorbells.
        is_self_audit = payload.get("code") == "camera_session"
        self._enqueue_payload(payload, silent=is_self_audit)
        return True

    def offer_silent(self, payload: dict[str, Any]) -> bool:
        if self.is_unpaired():
            return False
        is_ack = payload.get("type") == "command_ack"
        self._enqueue_payload(payload, silent=True, priority=is_ack)
        return True

    def persist_seq(self) -> None:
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
        with self._lock:
            self._ws_bridge = None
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
