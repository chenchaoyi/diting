"""Regression tests for Round 1 deep self-test reliability & security fixes."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from diting import cli, i18n
from diting.camera_checkup import assess_lan_host_camera, parse_onvif_probe_match
from diting.companion.camera import CameraSessionDriver
from diting.companion.relay_client import RelayClient
from diting.companion.ws_client import run_ws_session
from diting.familiarity import FamiliarityStore
from diting.lan import LANHost
from diting.lan_classify import classify, is_camera_vendor
from diting.network import NetworkInventory
from diting.sessions import SessionStore

_NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def _host(**overrides) -> LANHost:
    base = dict(
        mac="aa:bb:cc:dd:ee:01",
        ip="192.168.1.50",
        vendor=None,
        vendor_raw=None,
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        first_seen=_NOW,
        last_seen=_NOW,
        is_gateway=False,
        is_self=False,
        is_randomised_mac=False,
    )
    base.update(overrides)
    return LANHost(**base)


# 1. Paired DitingApp startup crash guard (_familiarity_store vs _familiarity)


def test_paired_diting_app_init_and_reload_does_not_crash(monkeypatch, tmp_path: Path) -> None:
    from diting.tui.app import DitingApp

    class _DummyClient:
        pending = 0
        dropped = 0
        consecutive_failures = 0

    class _DummySink:
        camera_enabled = False
        client = _DummyClient()

        def __init__(self) -> None:
            self.familiarity = None

        def set_familiarity(self, store) -> None:
            self.familiarity = store

        def offer(self, _ev) -> None:
            pass

        def flush(self, max_batch=None) -> None:
            pass

    dummy_sink = _DummySink()

    class _DummyBackend:
        name = "Dummy"

        def get_connection(self):
            return None

        def permission_state(self) -> str:
            return "granted"

    monkeypatch.setattr(
        "diting.companion.runtime.build_sink", lambda: dummy_sink
    )
    monkeypatch.setattr(
        "diting.companion.runtime.make_camera_driver",
        lambda sink, on_feedback=None: None,
    )

    app = DitingApp(
        backend=_DummyBackend(),
        inv=NetworkInventory(),
        familiarity_store_path=tmp_path / "fam.json",
    )
    assert app._companion_sink is dummy_sink
    assert dummy_sink.familiarity is app._familiarity_store
    assert app._familiarity_store is not None


# 2. Camera OUI vendor word-boundary precision (zero false positives)


@pytest.mark.parametrize(
    "benign_vendor",
    [
        "Murata Manufacturing Co., Ltd.",
        "Align Engineering LLC",
        "FACTS Engineering LLC",
        "Ingenico",
        "Ingenico International",
        "CRU-Dataport",
        "DataPower Technology",
        "Carlo Gavazzi Controls",
        "Shanghai Dahua Scale Factory",
        "Xiamen Rgblink Science & Technology",
    ],
)
def test_camera_vendor_rejects_benign_substring_false_positives(benign_vendor: str) -> None:
    assert is_camera_vendor(benign_vendor) is False
    assert classify(_host(vendor_raw=benign_vendor)) != "camera"


# 3. ONVIF XML parser rejects WSD printers, Windows hosts, and DTD/XXE bombs


def test_parse_onvif_rejects_wsd_printer_and_dtd_entity_bomb() -> None:
    wsd_printer = b"""<?xml version="1.0" encoding="UTF-8"?>
    <soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"
                   xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
      <soap:Body>
        <d:ProbeMatches>
          <d:ProbeMatch>
            <d:Types>wsdp:Device wprt:PrintDeviceType</d:Types>
            <d:XAddrs>http://192.168.1.20:3911/</d:XAddrs>
          </d:ProbeMatch>
        </d:ProbeMatches>
      </soap:Body>
    </soap:Envelope>
    """
    assert parse_onvif_probe_match(wsd_printer, "192.168.1.20") is None

    xxe_bomb = b"""<?xml version="1.0"?>
    <!DOCTYPE lolz [<!ENTITY lol "lol">]>
    <ProbeMatches><ProbeMatch>
      <Types>dn:NetworkVideoTransmitter</Types>
      <XAddrs>http://192.168.1.21/onvif/device_service</XAddrs>
    </ProbeMatch></ProbeMatches>
    """
    assert parse_onvif_probe_match(xxe_bomb, "192.168.1.21") is None


# 4. Generic port 8000 alone does not trigger a camera finding


def test_assess_lan_host_camera_ignores_standalone_port_8000() -> None:
    dev_server = _host(vendor="Apple", vendor_raw="Apple, Inc.")
    assert assess_lan_host_camera(dev_server, open_ports=(8000,)) is None

    # Corroborated with camera vendor or RTSP port still triggers high.
    hik = _host(vendor="Hikvision", vendor_raw="Hangzhou Hikvision Digital Technology Co.,Ltd.")
    finding = assess_lan_host_camera(hik, open_ports=(8000,))
    assert finding is not None
    assert finding.confidence == "high"


# 5. CLI checkup --json usage error contract


def test_checkup_json_usage_errors_emit_json_on_stderr(monkeypatch, capsys) -> None:
    saved = i18n._lang
    try:
        for argv in (
            ["diting", "checkup", "--bogus", "--json"],
            ["diting", "checkup", "--json", "--duration"],
        ):
            monkeypatch.setattr("sys.argv", argv)
            with pytest.raises(SystemExit) as exc:
                cli.main()
            assert exc.value.code == 2
            cap = capsys.readouterr()
            assert cap.out == ""
            err_obj = json.loads(cap.err)
            assert err_obj["code"] == 2
            assert isinstance(err_obj["error"], str) and err_obj["error"]
    finally:
        i18n.set_lang(saved)


# 6. FamiliarityStore thread safety under concurrent mutations + flush


def test_familiarity_store_thread_safe_concurrent_flush(tmp_path: Path) -> None:
    store = FamiliarityStore(tmp_path / "fam.json")
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            for i in range(150):
                store.observe_seen(f"ble:dev-{i % 40}", "ble", _NOW)
                if i % 10 == 0:
                    store.mark_trusted(f"ble:trusted-{i}", now=_NOW)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def flusher() -> None:
        try:
            for _ in range(30):
                store.flush(_NOW)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=flusher)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert errors == []
    assert store.is_trusted("ble:trusted-0")


# 7. WebSocket client raises on non-101 response so wake loop applies backoff


def test_ws_session_raises_on_http_429_handshake() -> None:
    async def _run() -> None:
        async def _handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.read(4096)
            writer.write(b"HTTP/1.1 429 Too Many Requests\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(_handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(ConnectionError, match="429"):
                await run_ws_session(
                    f"ws://127.0.0.1:{port}/v1/channel/test/ws?role=desktop",
                    {"authorization": "Bearer tok"},
                    lambda _m: None,
                    connect_timeout=2.0,
                )
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(_run())


# 8. CameraSessionDriver._seen_ids evicts expired command IDs


def test_camera_driver_evicts_expired_seen_ids() -> None:
    clock = [_NOW]

    class _StubSink:
        def __init__(self) -> None:
            self.cmds: list[dict] = []

        def drain_commands(self):
            out = list(self.cmds)
            self.cmds.clear()
            return out

    sink = _StubSink()
    driver = CameraSessionDriver(
        sink,
        lambda _a: None,
        now=lambda: clock[0],
        on_command=lambda _c: None,
    )
    sink.cmds.append({
        "cmd_id": "old-1",
        "cmd": "alert.mute",
        "exp": (_NOW + timedelta(seconds=10)).isoformat(),
    })
    driver.tick()
    assert "old-1" in driver._seen_ids

    clock[0] = _NOW + timedelta(seconds=30)
    sink.cmds.append({
        "cmd_id": "new-2",
        "cmd": "alert.mute",
        "exp": (clock[0] + timedelta(seconds=60)).isoformat(),
    })
    driver.tick()
    assert "old-1" not in driver._seen_ids
    assert "new-2" in driver._seen_ids


# 9. RelayClient.flush skips concurrent overlapping flushes


def test_relay_client_flush_prevents_concurrent_double_post() -> None:
    started = threading.Event()
    release = threading.Event()
    posts: list[bytes] = []

    def slow_transport(_url: str, _headers: dict, body: bytes) -> int:
        posts.append(body)
        started.set()
        release.wait(timeout=2.0)
        return 200

    client = RelayClient(
        "https://relay.example",
        "chan-1",
        "tok-1",
        transport=slow_transport,
    )
    client.enqueue({"seq": 1, "ct": "abc"})

    t1 = threading.Thread(target=client.flush)
    t1.start()
    assert started.wait(timeout=1.0)
    # Concurrent second flush must skip cleanly instead of double-POSTing seq=1.
    r2 = client.flush()
    assert r2.sent == 0
    release.set()
    t1.join(timeout=2.0)
    assert len(posts) == 1
    assert client.pending == 0


# 10. SessionStore.tail_lines(name, 0) returns empty list instead of whole file


def test_session_store_tail_lines_zero_returns_empty(tmp_path: Path) -> None:
    store = SessionStore(tmp_path)
    cap = tmp_path / "cap.jsonl"
    cap.write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
    store.write_record({
        "name": "s1",
        "pid": 999999,
        "capture_path": str(cap),
        "stderr_path": str(tmp_path / "err.log"),
        "started_at": _NOW.isoformat(),
        "status": "stopped",
    })
    assert store.tail_lines("s1", 0) == []
    assert store.tail_lines("s1", -3) == []
    assert len(store.tail_lines("s1", 1)) == 1
    time.sleep(0)
