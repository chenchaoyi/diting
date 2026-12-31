"""Relay client — POST sealed envelopes, with a Keep-Alive pool and priority lanes.

``offer``-side code enqueues (cheap, never blocks the event loop);
``flush`` drains the high-priority control/state lane first (``command_ack``,
``desktop_status``, ``lan_snapshot``, ``checkup_result``, ``insight``,
``link_state``, ``network_change``) before bulk discovery chatter so dense
office BLE churn can never starve remote controls or live Mac status.

Transport uses a thread-safe per-origin :class:`http.client.HTTPSConnection`
Keep-Alive pool sharing one pre-loaded :class:`ssl.SSLContext` so requests
reuse open TLS sockets instead of paying a cold TCP+TLS handshake and disk CA
PEM parse on every frame or envelope. The HTTP call remains injectable so
queue/flush logic stays hermetic in unit tests.
"""

from __future__ import annotations

import http.client
import json
import logging
import ssl
import threading
import time
import urllib.error
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote, urlsplit

log = logging.getLogger(__name__)

# (url, headers, body) -> HTTP status code; 0 means transport error.
Transport = Callable[[str, dict[str, str], bytes], int]
# (url, headers) -> response body bytes, or None on any error / non-2xx.
GetTransport = Callable[[str, dict[str, str]], "bytes | None"]
# (url, headers) -> HTTP status code; 0 means transport error.
DeleteTransport = Callable[[str, dict[str, str]], int]

# Permanent 4xx statuses indicate a malformed or oversized envelope that will
# never succeed on retry; drop the poison pill instead of deadlocking the queue.
# Auth (401/403), timeout (408), and rate-limit (429) remain retryable.
_RETRYABLE_CLIENT_ERRORS = frozenset({401, 403, 408, 429})

DEFAULT_MAX_QUEUE = 1000
DEFAULT_MAX_BULK_QUEUE = 256
CATEGORY_HEADER = "X-Diting-Category"
SILENT_HEADER = "X-Diting-Silent"
# Cloudflare's browser-integrity check rejects the default
# "Python-urllib" User-Agent with HTTP 403 (error 1010); send an explicit
# client UA so the relay (a CF Worker) accepts producer POSTs.
USER_AGENT = "diting-companion/1"


class _KeepAlivePool:
    """Thread-safe HTTP/1.1 Keep-Alive connection pool with one cached SSLContext."""

    _MAX_IDLE_PER_ORIGIN = 4

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._idle: dict[tuple[str, str, int], list[http.client.HTTPConnection]] = {}
        self._ssl_ctx: ssl.SSLContext | None = None

    def _get_ssl_context(self) -> ssl.SSLContext:
        with self._lock:
            if self._ssl_ctx is None:
                self._ssl_ctx = ssl.create_default_context()
            return self._ssl_ctx

    def _checkout(
        self, scheme: str, host: str, port: int, timeout: float,
    ) -> tuple[http.client.HTTPConnection, bool]:
        key = (scheme, host, port)
        with self._lock:
            bucket = self._idle.get(key)
            if bucket:
                conn = bucket.pop()
                conn.timeout = timeout
                if getattr(conn, "sock", None) is not None:
                    try:
                        conn.sock.settimeout(timeout)
                    except OSError:
                        pass
                return conn, True
        if scheme == "https":
            conn = http.client.HTTPSConnection(
                host, port, timeout=timeout, context=self._get_ssl_context(),
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        return conn, False

    def _checkin(
        self,
        scheme: str,
        host: str,
        port: int,
        conn: http.client.HTTPConnection,
    ) -> None:
        if getattr(conn, "sock", None) is None:
            return
        key = (scheme, host, port)
        with self._lock:
            bucket = self._idle.setdefault(key, [])
            if len(bucket) < self._MAX_IDLE_PER_ORIGIN:
                bucket.append(conn)
                return
        try:
            conn.close()
        except Exception:
            pass

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        body: bytes | None = None,
        timeout: float = 8.0,
    ) -> tuple[int, bytes | None]:
        parts = urlsplit(url)
        scheme = (parts.scheme or "").lower()
        host = parts.hostname
        if scheme not in ("http", "https") or not host:
            return 0, None
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            return 0, None
        target = parts.path or "/"
        if parts.query:
            target = f"{target}?{parts.query}"

        req_headers = {"Connection": "keep-alive", **headers}
        if body is not None and not any(k.lower() == "content-length" for k in req_headers):
            req_headers["Content-Length"] = str(len(body))

        for attempt in range(2):
            conn, reused = self._checkout(scheme, host, port, timeout)
            try:
                conn.request(method, target, body=body, headers=req_headers)
                resp = conn.getresponse()
                data = resp.read()
                status = int(resp.status)
                will_close = (resp.getheader("Connection") or "").lower() == "close"
                if will_close:
                    conn.close()
                else:
                    self._checkin(scheme, host, port, conn)
                return status, data
            except (
                urllib.error.URLError,
                http.client.HTTPException,
                OSError,
                ValueError,
            ):
                try:
                    conn.close()
                except Exception:
                    pass
                # If an idle keep-alive socket was closed by the edge, retry
                # once immediately on a fresh connection.
                if reused and attempt == 0:
                    continue
                return 0, None
        return 0, None


_HTTP_POOL = _KeepAlivePool()


def urllib_transport(url: str, headers: dict[str, str], body: bytes) -> int:
    status, _data = _HTTP_POOL.request(
        "POST", url, headers=headers, body=body, timeout=8.0,
    )
    return status


def _urllib_get_with_status(
    url: str, headers: dict[str, str],
) -> tuple[int, "bytes | None"]:
    status, data = _HTTP_POOL.request(
        "GET", url, headers=headers, body=None, timeout=5.0,
    )
    if 200 <= status < 300:
        return status, data
    return status, None


def urllib_get_transport(url: str, headers: dict[str, str]) -> "bytes | None":
    """GET ``url`` and return the response body, or None on any failure."""
    _status, body = _urllib_get_with_status(url, headers)
    return body


def urllib_delete_transport(url: str, headers: dict[str, str]) -> int:
    """DELETE ``url`` and return the HTTP status (or 0 on transport error)."""
    status, _data = _HTTP_POOL.request(
        "DELETE", url, headers=headers, body=None, timeout=5.0,
    )
    return status


@dataclass(frozen=True, slots=True)
class FlushReport:
    sent: int
    pending: int
    dropped: int


@dataclass(slots=True)
class _QueuedItem:
    envelope: dict[str, Any]
    category: str | None
    summary: str | None
    silent: bool
    critical: bool
    coalesce_key: str | None = None

    def as_legacy_tuple(self) -> tuple[dict[str, Any], str | None, str | None]:
        return (self.envelope, self.category, self.summary)


class _QueueCompatView:
    """List/deque-like view over ``(_high_queue, _bulk_queue)`` yielding legacy
    ``(envelope, category, summary)`` 3-tuples for backward-compatible callers/tests."""

    def __init__(self, client: "RelayClient") -> None:
        self._c = client

    def __len__(self) -> int:
        return self._c.pending

    def __bool__(self) -> bool:
        return self._c.pending > 0

    def __iter__(self):
        with self._c._lock:
            snap = [
                item.as_legacy_tuple()
                for item in (*self._c._high_queue, *self._c._bulk_queue)
            ]
        return iter(snap)

    def __getitem__(self, idx: int) -> tuple[dict[str, Any], str | None, str | None]:
        with self._c._lock:
            combined = [*self._c._high_queue, *self._c._bulk_queue]
            return combined[idx].as_legacy_tuple()

    def clear(self) -> None:
        with self._c._lock:
            self._c._high_queue.clear()
            self._c._bulk_queue.clear()

    def append(self, item: Any) -> None:
        if isinstance(item, _QueuedItem):
            with self._c._lock:
                self._c._bulk_queue.append(item)
            return
        if isinstance(item, tuple) and len(item) >= 3:
            env, cat, summary = item[0], item[1], item[2]
            silent = bool(item[3]) if len(item) >= 4 else False
            critical = bool(item[4]) if len(item) >= 5 else False
            self._c.enqueue(
                env,
                category=cat,
                summary=summary,
                silent=silent,
                critical=critical,
            )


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
        max_bulk_queue: int | None = None,
    ) -> None:
        self._base = relay_url.rstrip("/")
        self._channel = channel
        self._token = token
        self._transport = transport
        self._get_transport = get_transport
        self._delete_transport = delete_transport
        self._max = max(1, int(max_queue))
        self._max_bulk = (
            max(1, int(max_bulk_queue))
            if max_bulk_queue is not None
            else min(self._max, DEFAULT_MAX_BULK_QUEUE)
        )
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._high_queue: deque[_QueuedItem] = deque()
        self._bulk_queue: deque[_QueuedItem] = deque()
        self._queue = _QueueCompatView(self)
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
            return len(self._high_queue) + len(self._bulk_queue)

    @property
    def dropped(self) -> int:
        with self._lock:
            return self._dropped

    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._consecutive_failures

    @property
    def auth_rejected(self) -> bool:
        """True once the relay rejected credentials with HTTP 401/403."""
        with self._lock:
            return self._auth_rejected

    def _total_queued_unlocked(self) -> int:
        return len(self._high_queue) + len(self._bulk_queue)

    def _evict_one_unlocked(self) -> None:
        if self._bulk_queue:
            self._bulk_queue.popleft()
        elif self._high_queue:
            self._high_queue.popleft()
        else:
            return
        self._dropped += 1

    def enqueue(
        self,
        envelope: dict[str, Any],
        *,
        category: str | None = None,
        summary: str | None = None,
        silent: bool = False,
        critical: bool = False,
        priority: bool = False,
        coalesce_key: str | None = None,
    ) -> None:
        item = _QueuedItem(
            envelope=envelope,
            category=category,
            summary=summary,
            silent=silent,
            critical=critical,
            coalesce_key=coalesce_key,
        )
        with self._lock:
            if priority:
                if coalesce_key is not None and self._high_queue:
                    kept = [x for x in self._high_queue if x.coalesce_key != coalesce_key]
                    if len(kept) != len(self._high_queue):
                        self._high_queue = deque(kept)
                while self._total_queued_unlocked() >= self._max:
                    self._evict_one_unlocked()
                self._high_queue.append(item)
            else:
                if len(self._bulk_queue) >= self._max_bulk:
                    self._bulk_queue.popleft()
                    self._dropped += 1
                while self._total_queued_unlocked() >= self._max:
                    self._evict_one_unlocked()
                self._bulk_queue.append(item)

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
        """Drain the reverse command queue (phone→desktop)."""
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
        """POST one sealed media frame to the ephemeral `/media` route."""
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
        """Drain `_high_queue` first, then `_bulk_queue`."""
        if not self._flush_lock.acquire(blocking=False):
            with self._lock:
                return FlushReport(
                    sent=0,
                    pending=self._total_queued_unlocked(),
                    dropped=self._dropped,
                )
        try:
            return self._flush_locked(max_batch=max_batch, deadline_s=deadline_s)
        finally:
            self._flush_lock.release()

    def _peek_next_unlocked(self) -> tuple[deque[_QueuedItem], _QueuedItem] | None:
        if self._high_queue:
            return self._high_queue, self._high_queue[0]
        if self._bulk_queue:
            return self._bulk_queue, self._bulk_queue[0]
        return None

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
                    sent=0,
                    pending=self._total_queued_unlocked(),
                    dropped=self._dropped,
                )
            attempted = self._total_queued_unlocked() > 0
        sent = 0
        retryable_failure = False
        while True:
            if max_batch is not None and sent >= max_batch:
                break
            if deadline is not None and time.monotonic() >= deadline:
                break
            with self._lock:
                if self._closed:
                    break
                nxt = self._peek_next_unlocked()
                if nxt is None:
                    break
                lane, head = nxt
            status = self._post(
                head.envelope,
                head.category,
                head.summary,
                head.silent,
                head.critical,
            )
            if 200 <= status < 300:
                with self._lock:
                    if lane and lane[0] is head:
                        lane.popleft()
                    elif head in lane:
                        lane.remove(head)
                    self._auth_rejected = False
                sent += 1
            elif 400 <= status < 500 and status not in _RETRYABLE_CLIENT_ERRORS:
                log.warning(
                    "companion relay rejected envelope seq=%s with HTTP %d — dropping",
                    head.envelope.get("seq"),
                    status,
                )
                with self._lock:
                    if lane and lane[0] is head:
                        lane.popleft()
                    elif head in lane:
                        lane.remove(head)
                    self._dropped += 1
            else:
                if status in (401, 403):
                    with self._lock:
                        self._auth_rejected = True
                retryable_failure = True
                break
        with self._lock:
            if sent:
                self._consecutive_failures = 0
            elif attempted and retryable_failure:
                self._consecutive_failures += 1
            return FlushReport(
                sent=sent,
                pending=self._total_queued_unlocked(),
                dropped=self._dropped,
            )
