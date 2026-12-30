"""Relay client — POST sealed envelopes, with a bounded offline queue.

``offer``-side code enqueues (cheap, never blocks the event loop);
``flush`` drains the queue to the relay in sequence order. A failed POST
stops the flush and leaves the rest queued, preserving order for the next
attempt — retries are safe because the relay is idempotent on ``seq``.
When the queue is full the oldest envelope is dropped and counted, so the
loss is reported rather than silent.

The HTTP call is injectable so the queue/flush logic is testable without
a network; the default transport is stdlib ``urllib`` (no new dependency).
"""

from __future__ import annotations

import http.client
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

log = logging.getLogger(__name__)

# (url, headers, body) -> HTTP status code; 0 means transport error.
Transport = Callable[[str, dict[str, str], bytes], int]
# (url, headers) -> response body bytes, or None on any error / non-2xx.
# Separate from Transport because presence is a GET that needs the body,
# while the producer path is a POST that only needs the status.
GetTransport = Callable[[str, dict[str, str]], "bytes | None"]
# (url, headers) -> HTTP status code; 0 means transport error.
DeleteTransport = Callable[[str, dict[str, str]], int]

# Permanent 4xx statuses indicate a malformed or oversized envelope that will
# never succeed on retry; drop the poison pill instead of deadlocking the queue.
# Auth (401/403), timeout (408), and rate-limit (429) remain retryable.
_RETRYABLE_CLIENT_ERRORS = frozenset({401, 403, 408, 429})

DEFAULT_MAX_QUEUE = 1000
CATEGORY_HEADER = "X-Diting-Category"
SILENT_HEADER = "X-Diting-Silent"
# Cloudflare's browser-integrity check rejects the default
# "Python-urllib" User-Agent with HTTP 403 (error 1010); send an explicit
# client UA so the relay (a CF Worker) accepts producer POSTs.
USER_AGENT = "diting-companion/1"


def urllib_transport(url: str, headers: dict[str, str], body: bytes) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, http.client.HTTPException, OSError):
        return 0


def _urllib_get_with_status(
    url: str, headers: dict[str, str],
) -> tuple[int, "bytes | None"]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            if 200 <= resp.status < 300:
                return resp.status, resp.read()
            return resp.status, None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, http.client.HTTPException, OSError):
        return 0, None


def urllib_get_transport(url: str, headers: dict[str, str]) -> "bytes | None":
    """GET ``url`` and return the response body, or None on any failure.

    Short timeout — the presence poll runs on a UI timer and must never
    block the screen; a slow/absent relay degrades to the "can't
    confirm" state rather than hanging."""
    _status, body = _urllib_get_with_status(url, headers)
    return body


def urllib_delete_transport(url: str, headers: dict[str, str]) -> int:
    """DELETE ``url`` and return the HTTP status (or 0 on transport error)."""
    req = urllib.request.Request(url, headers=headers, method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, http.client.HTTPException, OSError):
        return 0


@dataclass(frozen=True, slots=True)
class FlushReport:
    sent: int
    pending: int
    dropped: int


class RelayClient:
    def __init__(
        self,
        relay_url: str,
        channel: str,
        token: str,
        *,
        transport: Transport = urllib_transport,
        get_transport: GetTransport = urllib_get_transport,
        delete_transport: DeleteTransport = urllib_delete_transport,
        max_queue: int = DEFAULT_MAX_QUEUE,
    ) -> None:
        self._base = relay_url.rstrip("/")
        self._channel = channel
        self._token = token
        self._transport = transport
        self._get_transport = get_transport
        self._delete_transport = delete_transport
        self._max = max_queue
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._queue: deque[tuple[dict[str, Any], str | None, str | None]] = deque()
        self._silent_ids: set[int] = set()
        self._critical_ids: set[int] = set()
        self._dropped = 0
        self._consecutive_failures = 0
        self._auth_rejected = False
        self._closed = False

    @property
    def channel(self) -> str:
        return self._channel

    @property
    def relay_url(self) -> str:
        return self._base

    def close(self) -> None:
        """Mark the client closed so any in-progress or future ``flush()``
        stops issuing further POSTs immediately."""
        with self._lock:
            self._closed = True

    @property
    def uses_default_transport(self) -> bool:
        return self._get_transport is urllib_get_transport

    def ws_url(self, role: str = "desktop") -> str:
        base = self._base
        if base.startswith("https://"):
            ws_base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            ws_base = "ws://" + base[len("http://") :]
        else:
            ws_base = base
        return f"{ws_base}/v1/channel/{quote(self._channel, safe='')}/ws?role={quote(role, safe='')}"

    def auth_headers(self) -> dict[str, str]:
        return {
            "authorization": f"Bearer {self._token}",
            "user-agent": USER_AGENT,
        }

    @property
    def pending(self) -> int:
        with self._lock:
            return len(self._queue)

    @property
    def dropped(self) -> int:
        with self._lock:
            return self._dropped

    @property
    def consecutive_failures(self) -> int:
        """Consecutive flushes that attempted delivery and sent nothing.
        Any successful send (even partial) resets it; a flush against an
        empty queue proves nothing and leaves it unchanged. The subtitle
        chip uses this to tell a sustained relay outage apart from a
        transient blip."""
        with self._lock:
            return self._consecutive_failures

    @property
    def auth_rejected(self) -> bool:
        """True once the relay rejected credentials with HTTP 401/403."""
        with self._lock:
            return self._auth_rejected

    def enqueue(
        self,
        envelope: dict[str, Any],
        *,
        category: str | None = None,
        summary: str | None = None,
        silent: bool = False,
        critical: bool = False,
    ) -> None:
        with self._lock:
            if len(self._queue) >= self._max:
                evicted = self._queue.popleft()  # drop oldest — bounded, never silent
                self._silent_ids.discard(id(evicted[0]))
                self._critical_ids.discard(id(evicted[0]))
                self._dropped += 1
            if silent:
                self._silent_ids.add(id(envelope))
            elif critical:
                self._critical_ids.add(id(envelope))
            self._queue.append((envelope, category, summary))

    def delete_channel(self) -> bool:
        """Best-effort DELETE /v1/channel/{id} so the relay purges the channel,
        queued envelopes, and APNs token on unpair / re-pair. Never raises."""
        headers = {
            "authorization": f"Bearer {self._token}",
            "user-agent": USER_AGENT,
        }
        try:
            status = self._delete_transport(self._url(), headers)
        except Exception:
            return False
        return (200 <= status < 300) or status == 404

    def _url(self) -> str:
        return f"{self._base}/v1/channel/{quote(self._channel, safe='')}"

    def fetch_presence(self) -> "dict[str, Any] | None":
        """GET the channel's connected-phone count, or None on any
        failure. Returns the relay's ``{active, ttl_s, as_of}`` parsed
        from JSON. Count-only — carries no device identity. Never
        raises: a transport error, non-2xx, or unparseable body all
        degrade to None so the caller can show a "can't confirm" state
        rather than crash the screen."""
        headers = {
            "authorization": f"Bearer {self._token}",
            "user-agent": USER_AGENT,
        }
        raw = self._get_transport(f"{self._url()}/presence", headers)
        if not raw:
            return None
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not isinstance(obj, dict) or not isinstance(obj.get("active"), int):
            return None
        return obj

    def poll_commands(self) -> list[dict[str, Any]]:
        """Drain the reverse command queue (phone→desktop). GETs the
        delete-on-delivery `/command` route and returns the sealed command
        envelopes, or [] on any failure. Never raises — a transport error
        or bad body degrades to "no commands this tick"."""
        with self._lock:
            if self._closed or self._auth_rejected:
                return []
        headers = {
            "authorization": f"Bearer {self._token}",
            "user-agent": USER_AGENT,
        }
        if self._get_transport is urllib_get_transport:
            status, raw = _urllib_get_with_status(f"{self._url()}/command", headers)
            if status in (401, 403):
                with self._lock:
                    self._auth_rejected = True
                return []
        else:
            raw = self._get_transport(f"{self._url()}/command", headers)
        if not raw:
            return []
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            return []
        envelopes = obj.get("envelopes") if isinstance(obj, dict) else None
        return [e for e in envelopes if isinstance(e, dict)] if isinstance(envelopes, list) else []

    def post_media(self, envelope: dict[str, Any]) -> int:
        """POST one sealed media frame to the ephemeral `/media` route.
        Returns the HTTP status (0 on transport error). No push/category
        sibling — media never rings the doorbell."""
        headers = {
            "authorization": f"Bearer {self._token}",
            "content-type": "application/json",
            "user-agent": USER_AGENT,
        }
        body = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        status = self._transport(f"{self._url()}/media", headers, body)
        if status in (401, 403):
            with self._lock:
                self._auth_rejected = True
        return status

    def _post(
        self,
        envelope: dict[str, Any],
        category: str | None,
        summary: str | None,
        silent: bool = False,
        critical: bool = False,
    ) -> int:
        headers = {
            "authorization": f"Bearer {self._token}",
            "content-type": "application/json",
            "user-agent": USER_AGENT,
        }
        if silent:
            headers[SILENT_HEADER] = "1"
        if category and not silent:
            headers[CATEGORY_HEADER] = category
        # The cleartext summary rides as a `push` sibling of the envelope;
        # the relay strips it before storing and shows it on the doorbell.
        payload: dict[str, Any] = envelope
        if not silent and (summary or category or critical):
            push: dict[str, Any] = {}
            if summary:
                push["body"] = summary
            if category:
                push["category"] = category
            if critical:
                push["critical"] = True
            payload = {**envelope, "push": push}
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return self._transport(self._url(), headers, body)

    def flush(
        self,
        max_batch: int | None = None,
        *,
        deadline_s: float | None = None,
    ) -> FlushReport:
        """Drain the queue in order until empty, a retryable POST fails, or —
        when ``max_batch`` is a positive int — this call has sent that many
        envelopes. When ``deadline_s`` is given, stop starting new POSTs once
        the monotonic deadline elapses. Permanent 4xx poison-pill rejections
        (400/404/413/422) drop the offending head envelope instead of
        head-of-line blocking later envelopes. Thread-safe with concurrent
        :meth:`enqueue` calls; a second concurrent ``flush()`` skips cleanly
        rather than double-POSTing."""
        if not self._flush_lock.acquire(blocking=False):
            with self._lock:
                return FlushReport(
                    sent=0, pending=len(self._queue), dropped=self._dropped
                )
        try:
            return self._flush_locked(max_batch=max_batch, deadline_s=deadline_s)
        finally:
            self._flush_lock.release()

    def _flush_locked(
        self,
        max_batch: int | None = None,
        *,
        deadline_s: float | None = None,
    ) -> FlushReport:
        deadline = (time.monotonic() + deadline_s) if deadline_s is not None else None
        with self._lock:
            if self._closed:
                return FlushReport(
                    sent=0, pending=len(self._queue), dropped=self._dropped
                )
            attempted = bool(self._queue)
        sent = 0
        retryable_failure = False
        while True:
            if max_batch is not None and sent >= max_batch:
                break  # batch full — leave the rest for the next flush
            if deadline is not None and time.monotonic() >= deadline:
                break  # wall-clock budget exhausted — resume next tick
            with self._lock:
                if self._closed or not self._queue:
                    break
                head = self._queue[0]
                is_silent = id(head[0]) in self._silent_ids
                is_critical = id(head[0]) in self._critical_ids
            envelope, category, summary = head
            status = self._post(
                envelope, category, summary, is_silent, is_critical
            )
            if 200 <= status < 300:
                with self._lock:
                    if self._queue and self._queue[0] is head:
                        self._queue.popleft()
                    self._silent_ids.discard(id(envelope))
                    self._critical_ids.discard(id(envelope))
                    self._auth_rejected = False
                sent += 1
            elif 400 <= status < 500 and status not in _RETRYABLE_CLIENT_ERRORS:
                # Permanent client error (malformed/oversized envelope): drop
                # the poison pill rather than deadlocking the queue forever.
                log.warning(
                    "companion relay rejected envelope seq=%s with HTTP %d — dropping",
                    envelope.get("seq"),
                    status,
                )
                with self._lock:
                    if self._queue and self._queue[0] is head:
                        self._queue.popleft()
                    self._silent_ids.discard(id(envelope))
                    self._critical_ids.discard(id(envelope))
                    self._dropped += 1
            else:
                if status in (401, 403):
                    with self._lock:
                        self._auth_rejected = True
                retryable_failure = True
                break  # keep the rest queued in order; try again later
        with self._lock:
            if sent:
                self._consecutive_failures = 0
            elif attempted and retryable_failure:
                self._consecutive_failures += 1
            return FlushReport(sent=sent, pending=len(self._queue), dropped=self._dropped)
