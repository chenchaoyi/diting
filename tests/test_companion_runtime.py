"""Runtime glue: build_sink gating + the header status chip."""

from __future__ import annotations

import asyncio
import json

from diting.companion import runtime
from diting.companion.relay_client import RelayClient
from diting.companion.state import PairingState


def test_build_sink_none_when_unpaired(tmp_path):
    assert runtime.build_sink(tmp_path / "absent.json") is None


def test_build_sink_none_when_disabled_env(tmp_path, monkeypatch):
    path = tmp_path / "companion.json"
    PairingState.generate("https://r.example").save(path)
    monkeypatch.setenv("DITING_COMPANION", "0")
    assert runtime.build_sink(path) is None


def test_build_sink_when_paired(tmp_path, monkeypatch):
    # Hermetic against an ambient DITING_COMPANION=0 (e.g. a self-test
    # shell that exported the mute) — this case asserts the paired path.
    monkeypatch.delenv("DITING_COMPANION", raising=False)
    path = tmp_path / "companion.json"
    st = PairingState.generate("https://r.example")
    st.save(path)
    sink = runtime.build_sink(path)
    assert sink is not None
    assert sink.client.pending == 0


class _Sink:
    def __init__(self, c):
        self.client = c


def test_subtitle_chip_states(monkeypatch):
    from diting import i18n

    monkeypatch.setattr(i18n, "_lang", i18n.EN)
    client = RelayClient("https://r.example", "c", "tok")
    sink = _Sink(client)
    assert runtime.subtitle_chip(sink) == "companion: on"
    client._queue.append(({"seq": 1}, None, None))
    assert "1 queued" in runtime.subtitle_chip(sink)
    client._dropped = 2
    chip = runtime.subtitle_chip(sink)
    assert "1 queued" in chip and "2 dropped" in chip


def _failing_client(failures: int) -> RelayClient:
    """A client with one queued envelope and `failures` consecutive
    fully-failed flushes behind it (transport error 0)."""
    client = RelayClient("https://r.example", "c", "tok",
                         transport=lambda url, headers, body: 0)
    client.enqueue({"seq": 1})
    for _ in range(failures):
        client.flush()
    return client


def test_subtitle_chip_unreachable_at_threshold(monkeypatch):
    from diting import i18n

    monkeypatch.setattr(i18n, "_lang", i18n.EN)
    sink = _Sink(_failing_client(3))
    chip = runtime.subtitle_chip(sink)
    assert "1 queued" in chip and "relay unreachable" in chip


def test_subtitle_chip_plain_below_threshold(monkeypatch):
    from diting import i18n

    monkeypatch.setattr(i18n, "_lang", i18n.EN)
    sink = _Sink(_failing_client(2))
    chip = runtime.subtitle_chip(sink)
    assert "1 queued" in chip and "relay unreachable" not in chip


def test_subtitle_chip_recovers_after_successful_send(monkeypatch):
    from diting import i18n

    monkeypatch.setattr(i18n, "_lang", i18n.EN)
    client = _failing_client(3)
    sink = _Sink(client)
    assert "relay unreachable" in runtime.subtitle_chip(sink)
    # Relay comes back: the drain succeeds and the annotation drops with it.
    client._transport = lambda url, headers, body: 200
    client.enqueue({"seq": 2})
    client.flush()
    chip = runtime.subtitle_chip(sink)
    assert "relay unreachable" not in chip and chip == "companion: on"


class _FlushSink:
    """Minimal sink for flush_loop: forwards flush to a real RelayClient."""

    def __init__(self, client):
        self.client = client

    def flush(self, max_batch=None):
        return self.client.flush(max_batch)


def test_flush_loop_drains_backlog_across_cycles():
    # A backlog deeper than one batch drains to empty across successive
    # periodic flushes — each cycle sends at most DEFAULT_FLUSH_BATCH — with
    # no loss or reordering.
    sent: list[int] = []

    def tx(url, headers, body):
        sent.append(json.loads(body)["seq"])
        return 200

    client = RelayClient("https://r.example", "c", "tok", transport=tx)
    total = runtime.DEFAULT_FLUSH_BATCH * 2 + 5  # spans 3 cycles
    for s in range(1, total + 1):
        client.enqueue({"seq": s})
    sink = _FlushSink(client)

    async def run():
        task = asyncio.create_task(runtime.flush_loop(sink, interval=0))
        for _ in range(500):  # bounded wait — in-memory transport drains fast
            if client.pending == 0:
                break
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run())
    assert client.pending == 0
    assert sent == list(range(1, total + 1))  # in order, nothing lost
    # More than one cycle was needed — never a single all-or-nothing burst.
    assert total > runtime.DEFAULT_FLUSH_BATCH


def test_command_poll_loop_stops_camera_on_cancel_and_disk_disable(tmp_path):
    import threading
    from datetime import datetime, timedelta, timezone

    from diting.companion.crypto import seal_command
    from diting.companion.push_policy import PushPolicy
    from diting.companion.sink import CompanionSink

    path = tmp_path / "companion.json"
    st = PairingState.generate("https://r.example")
    st.camera_enabled = True
    st.save(path)

    poll_calls = 0
    tz = timezone(timedelta(hours=8))
    start_env = seal_command(
        st.key_bytes(),
        channel=st.channel,
        seq=1,
        ts=datetime.now(tz).isoformat(),
        command={
            "cmd": "camera.start",
            "cmd_id": "s-1",
            "exp": (datetime.now(tz) + timedelta(seconds=60)).isoformat(),
        },
    )

    def get_tx(url, headers):
        nonlocal poll_calls
        poll_calls += 1
        if poll_calls == 1:
            return json.dumps({"envelopes": [start_env]}).encode()
        return b'{"envelopes":[]}'

    client = RelayClient(
        st.relay_url, st.channel, st.relay_token(),
        transport=lambda u, h, b: 200,
        get_transport=get_tx,
    )
    sink = CompanionSink(st, client, PushPolicy(), state_path=path)

    streams = []

    class _Stream:
        def __init__(self):
            self.closed = False
            self._ev = threading.Event()

        def frames(self):
            self._ev.wait(timeout=2)
            return
            yield

        def close(self):
            self.closed = True
            self._ev.set()

    def open_stream(**_kw):
        s = _Stream()
        streams.append(s)
        return s

    async def run():
        task = asyncio.create_task(
            runtime.command_poll_loop(sink, open_stream=open_stream, interval=0.005)
        )
        # Wait until camera.start opened a stream.
        for _ in range(200):
            if streams:
                break
            await asyncio.sleep(0.005)
        assert len(streams) == 1 and not streams[0].closed

        # External `diting companion camera off` on disk must close the stream
        # and stop polling /command.
        runtime.disable_camera(path)
        for _ in range(200):
            if streams[0].closed:
                break
            await asyncio.sleep(0.005)
        assert streams[0].closed
        polls_after_disable = poll_calls
        await asyncio.sleep(0.03)
        assert poll_calls == polls_after_disable

        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run())
