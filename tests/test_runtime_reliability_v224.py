"""Regression tests for CI/release & core runtime reliability hardening."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from diting import _helper
from diting.analyze import analyze
from diting.cli.capture_cmd import _run_capture
from diting.cli.companion_cmd import _run_companion
from diting.cli.replay_cmd import _run_replay
from diting.cli.sensors_cmd import _print_connection
from diting.cli.troubleshoot_cmd import diagnose_from_connection, diagnose_from_report
from diting.companion.camera import CameraSessionDriver
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState
from diting.companion.ws_client import OP_CONT, OP_TEXT, WSAuthError, compute_accept_key, run_ws_session
from diting.environment import EnvironmentMonitor
from diting.event_log import EventLogger
from diting.familiarity import FamiliarityStore
from diting.lan import LANInventoryPoller
from diting.latency import LatencyPoller
from diting.models import Connection
from diting.network import NetworkInventory
from diting.poller import RoamEvent
from diting.sessions import SessionStore
from diting.threats import ThreatEngine


def test_companion_help_and_relay_validation_do_not_destroy_pairing(monkeypatch, tmp_path, capsys):
    """`companion unpair --help`, `pair --help`, and invalid `--relay=` must
    never delete the remote channel or local pairing state."""
    from diting.companion import runtime as cruntime
    from diting.companion import state as cstate

    state_file = tmp_path / "diting-companion.json"
    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.save(state_file)
    monkeypatch.setattr(cstate, "default_state_path", lambda: state_file)
    monkeypatch.setattr(
        cstate,
        "load_state",
        lambda path=None: cstate.load_state.__wrapped__(state_file)
        if hasattr(cstate.load_state, "__wrapped__")
        else (PairingState.from_dict(json.loads(state_file.read_text())) if state_file.exists() else None),
    )
    deleted: list[str] = []
    monkeypatch.setattr(cruntime, "delete_remote_channel", lambda s: deleted.append(s.channel))

    _run_companion(["unpair", "--help"])
    assert deleted == []
    assert state_file.exists()
    assert "companion" in capsys.readouterr().out.lower()

    _run_companion(["pair", "--help"])
    assert deleted == []
    assert state_file.exists()

    with pytest.raises(SystemExit) as exc:
        _run_companion(["pair", "--relay="])
    assert exc.value.code == 2
    assert deleted == []
    assert state_file.exists()

    with pytest.raises(SystemExit) as exc2:
        _run_companion(["pair", "--relay", "ftp://bad.example"])
    assert exc2.value.code == 2
    assert deleted == []
    assert state_file.exists()


def test_session_store_rejects_non_positive_and_bool_pids(monkeypatch, tmp_path):
    """Corrupted pid <= 0 or bool must never be treated as alive or passed to os.kill."""
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr("os.kill", lambda pid, sig: killed.append((pid, sig)))

    assert SessionStore.pid_alive(-1) is False
    assert SessionStore.pid_alive(0) is False
    assert SessionStore.pid_alive(True) is False  # type: ignore[arg-type]
    assert killed == []

    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    store = SessionStore()
    rec_path = store._record_path("bad")
    rec_path.parent.mkdir(parents=True, exist_ok=True)
    rec_path.write_text(
        json.dumps({"name": "bad", "pid": -1, "status": "running", "capture_path": str(tmp_path / "a.jsonl")}),
        encoding="utf-8",
    )
    assert store.stop("bad") == "exited"
    assert killed == []


def test_capture_start_validates_flags_before_spawn(monkeypatch, tmp_path):
    """Invalid --sensors / --duration / missing --out dir must exit 2 before spawn."""
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    spawned: list[object] = []
    monkeypatch.setattr(SessionStore, "_spawn", staticmethod(lambda argv, err: spawned.append(argv) or 12345))

    with pytest.raises(SystemExit) as e1:
        _run_capture(["start", "--name", "bad1", "--sensors", "bogus_sensor"])
    assert e1.value.code == 2

    with pytest.raises(SystemExit) as e2:
        _run_capture(["start", "--name", "bad2", "--duration", "notaduration"])
    assert e2.value.code == 2

    with pytest.raises(SystemExit) as e3:
        _run_capture(["start", "--name", "bad3", "--out", str(tmp_path / "missing_dir" / "a.jsonl")])
    assert e3.value.code == 2

    assert spawned == []


def test_replay_speed_zero_and_nan_rejection(tmp_path, capsys):
    """`replay --speed 0` replays immediately; `NaN` / negative are rejected with exit 2."""
    log = tmp_path / "cap.jsonl"
    log.write_text(
        json.dumps({"ts": "2026-12-07T10:00:00+08:00", "type": "session_meta", "scene": "home"}) + "\n",
        encoding="utf-8",
    )
    _run_replay(["--speed", "0", str(log)])
    assert "session_meta" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        _run_replay(["--speed", "nan", str(log)])
    assert exc.value.code == 2


def test_troubleshoot_empty_log_and_warn_contradiction():
    """0-event log warns insufficient telemetry; WARN verdict never says link looks healthy."""
    empty_rep = analyze([])
    for scenario in ("zoom", "slow", "roam"):
        diag = diagnose_from_report(scenario, empty_rep)
        assert diag["verdict"] == "warn"
        assert diag["checks"][0]["name"] == "telemetry"

    weak_conn = Connection(
        ssid="Corp", bssid="aa:bb:cc:dd:ee:ff", rssi_dbm=-71, noise_dbm=-92,
        tx_rate_mbps=200.0, channel=60, channel_width_mhz=20, channel_band="5 GHz",
        phy_mode="802.11ax", security="WPA2 Personal", mcs_index=7, nss=2,
        timestamp=datetime.now(timezone.utc),
    )
    live = diagnose_from_connection("zoom", weak_conn)
    assert live["verdict"] == "warn"
    assert not any("looks healthy" in r for r in live["recommendations"])


def test_status_human_hides_contradictory_max_link(capsys):
    """When CoreWLAN reports stale max_link < tx_rate, human status omits Max Link."""
    conn = Connection(
        ssid="Corp", bssid="aa:bb:cc:dd:ee:ff", rssi_dbm=-48, noise_dbm=-100,
        tx_rate_mbps=286.0, channel=60, channel_width_mhz=20, channel_band="5 GHz",
        phy_mode="802.11ax", security="WPA2 Enterprise", mcs_index=11, nss=2,
        timestamp=datetime.now(timezone.utc), max_link_speed_mbps=229,
    )
    _print_connection(conn, NetworkInventory())
    out = capsys.readouterr().out
    assert "286.0 Mbps" in out
    assert "Max Link" not in out


def test_event_logger_survives_rotation_open_oserror(monkeypatch, tmp_path):
    """If reopening the log file during rotation raises OSError, subsequent
    writes must not crash with ValueError: I/O operation on closed file."""
    log_path = tmp_path / "events.jsonl"
    logger = EventLogger.to_path(log_path, max_bytes=40, max_backups=2)
    calls = {"n": 0}
    real_open = __import__("diting.event_log", fromlist=["open_private_append"]).open_private_append

    def _flaky_open(path, mode=0o600):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return real_open(path, mode=mode)

    monkeypatch.setattr("diting.event_log.open_private_append", _flaky_open)
    logger.emit_scan_summary(neighbor_count=10, co_channel_count=2, current_channel=36)
    # Triggers rotation -> _flaky_open raises OSError on call 1
    logger.emit_scan_summary(neighbor_count=11, co_channel_count=3, current_channel=36)
    # Subsequent emit must not raise ValueError: I/O operation on closed file
    logger.emit_scan_summary(neighbor_count=12, co_channel_count=4, current_channel=60)
    logger.close()
    assert calls["n"] >= 1


def test_threat_engine_roam_downgrade_and_follows_you_no_storm():
    """Roam carrying `security` triggers security_downgrade; `follows_you`
    tracks `stable_id` and does not re-fire every 5 min without a new epoch."""
    eng = ThreatEngine(follows_min_locations=2, cooldown_s=60.0)
    t0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)

    # Wire EventLogger -> ThreatEngine to test RoamEvent.security end-to-end.
    logger = EventLogger.disabled()
    logger.add_observer(eng.observe)
    eng.observe({"type": "link_state", "state": "associated", "ssid": "Cafe", "bssid": "aa:bb:cc:00:00:01", "security": "WPA2 Personal"})
    roam = RoamEvent(
        timestamp=t0,
        previous_bssid="aa:bb:cc:00:00:01",
        previous_channel=36,
        new_bssid="aa:bb:cc:00:00:02",
        new_channel=6,
        previous_ssid="Cafe",
        new_ssid="Cafe",
        security="Open",
    )
    logger.emit_roam(roam, kind="inter_ap", ssid="Cafe")
    alerts = eng.collect(t0)
    assert any(a.code == "security_downgrade" for a in alerts)

    # follows_you across 2 epochs with rotating CoreBluetooth UUIDs but same stable_id.
    eng.observe({"type": "ble_device_seen", "familiarity": "first_time", "identifier": "uuid-1", "stable_id": "stable-tracker"})
    eng.observe({"type": "network_change", "previous_router_ip": "192.168.1.1", "new_router_ip": "10.0.0.1", "previous_ssid": "Home", "new_ssid": "Cafe", "previous_bssid": "11:11:11:11:11:11", "new_bssid": "22:22:22:22:22:22"})
    eng.observe({"type": "ble_device_seen", "familiarity": "first_time", "identifier": "uuid-2", "stable_id": "stable-tracker"})
    a1 = eng.collect(t0 + timedelta(seconds=10))
    assert [a.code for a in a1].count("follows_you") == 1
    assert a1[0].detail["identifier"] == "stable-tracker"

    # After cooldown passes with NO new epoch, must NOT re-fire!
    a2 = eng.collect(t0 + timedelta(minutes=10))
    assert not any(a.code == "follows_you" for a in a2)

    # Entering a 3rd location and seeing the device again DOES re-alert once.
    eng.observe({"type": "network_change", "previous_router_ip": "10.0.0.1", "new_router_ip": "172.16.0.1", "previous_ssid": "Cafe", "new_ssid": "Hotel", "previous_bssid": "22:22:22:22:22:22", "new_bssid": "33:33:33:33:33:33"})
    eng.observe({"type": "ble_device_seen", "familiarity": "first_time", "identifier": "uuid-3", "stable_id": "stable-tracker"})
    a3 = eng.collect(t0 + timedelta(minutes=15))
    assert [a.code for a in a3].count("follows_you") == 1


def test_environment_monitor_fuses_colocated_stir_across_ticks():
    """Two co-located APs spiking 2s apart (1 Hz associated vs 7s scan neighbor)
    must fuse to confidence='high'."""
    inv = NetworkInventory()
    mon = EnvironmentMonitor(inventory=inv)
    t0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
    # Seed quiet baseline for two co-located BSSIDs (same physical AP).
    ap1 = "1c:28:af:5e:9d:a1"
    ap2 = "1c:28:af:5e:9d:b1"
    for i in range(40):
        ts = t0 + timedelta(seconds=i)
        mon.ingest(ap1, -50, ts, ssid="Home")
        if i % 4 == 0:
            mon.ingest(ap2, -52, ts, ssid="Home-5G")
    # Spike ap1 at t+42
    for j, r in enumerate((-50, -64, -48, -66)):
        mon.ingest(ap1, r, t0 + timedelta(seconds=41 + j * 0.5), ssid="Home")
    ev1 = mon.fire_events(t0 + timedelta(seconds=43))
    assert len(ev1) == 1 and ev1[0].confidence == "medium"
    # Spike ap2 2s later -> within 5s spike window -> fuses to high!
    for j, r in enumerate((-52, -68, -50, -70)):
        mon.ingest(ap2, r, t0 + timedelta(seconds=43.5 + j * 0.5), ssid="Home-5G")
    ev2 = mon.fire_events(t0 + timedelta(seconds=45))
    assert len(ev2) == 1 and ev2[0].confidence == "high"


def test_familiarity_prune_retains_trusted_and_muted(tmp_path):
    """_prune() must never evict trusted=True or unexpired muted_until records
    when total entities exceed _MAX_ENTITIES."""
    from diting import familiarity as fam

    store = FamiliarityStore(tmp_path / "fam.json")
    t0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
    store.observe_seen("ble:trusted", "ble", t0 - timedelta(days=60))
    store.mark_trusted("ble:trusted")
    store.observe_seen("ble:muted", "ble", t0 - timedelta(days=40))
    store.mute("ble:muted", duration_s=86400.0, now=t0)
    # Add > _MAX_ENTITIES newer unpinned rows
    old_cap = fam._MAX_ENTITIES
    try:
        fam._MAX_ENTITIES = 5
        for i in range(10):
            store.observe_seen(f"ble:ephemeral-{i}", "ble", t0 + timedelta(seconds=i))
        store._prune(t0 + timedelta(seconds=20))
    finally:
        fam._MAX_ENTITIES = old_cap
    assert store.record("ble:trusted") is not None
    assert store.record("ble:muted") is not None


def test_lan_and_latency_pollers_stop_cleanly_and_lan_dedup_rdns():
    """LatencyPoller & LANInventoryPoller stop() wakes events() cleanly;
    LANInventoryPoller deduplicates multi-IP MACs and preserves hostname on rDNS None."""
    async def _run():
        lp = LatencyPoller(gateway_ip="192.0.2.1", wan_ip=None, interval_s=60.0)
        async def _consume():
            async for _ in lp.events():
                pass
        task = asyncio.create_task(_consume())
        await asyncio.sleep(0.05)
        lp.stop()
        await asyncio.wait_for(task, timeout=2.0)

        conn = Connection(
            ssid="Home", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=-50, noise_dbm=-90,
            tx_rate_mbps=300.0, channel=36, channel_width_mhz=80, channel_band="5 GHz",
            phy_mode="802.11ax", security="WPA2 Personal", mcs_index=7, nss=2,
            timestamp=datetime.now(timezone.utc), ip_address="192.168.1.50",
            router_ip="192.168.1.1", interface_mac="aa:bb:cc:dd:ee:50",
        )
        poller = LANInventoryPoller(connection_provider=lambda: conn, sweep_interval_s=60.0)
        now = datetime.now(timezone.utc)
        # Multi-IP router MAC (192.168.1.1 + 192.168.1.254) must deduplicate to gateway IP
        # without emitting a false DHCP rotation event.
        await poller._merge_arp_into_state(
            [
                ("192.168.1.1", "00:11:22:33:44:55", "en0"),
                ("192.168.1.254", "00:11:22:33:44:55", "en0"),
            ],
            conn=conn,
            now=now,
        )
        assert poller._state["00:11:22:33:44:55"].ip == "192.168.1.1"
        assert poller._state["00:11:22:33:44:55"].is_gateway is True
        assert poller.drain_transitions() == []

        # Existing hostname is preserved when rDNS returns None on a later sweep.
        from dataclasses import replace
        poller._state["00:11:22:33:44:66"] = replace(
            poller._state["00:11:22:33:44:55"],
            mac="00:11:22:33:44:66",
            ip="192.168.1.66",
            hostname="nas.local",
            is_gateway=False,
        )
        await poller._merge_arp_into_state(
            [("192.168.1.66", "00:11:22:33:44:66", "en0")],
            conn=conn,
            now=now + timedelta(seconds=60),
        )
        assert poller._state["00:11:22:33:44:66"].hostname == "nas.local"

    asyncio.run(_run())


def test_camera_driver_cleans_up_on_eof_and_sink_mark_unpaired(tmp_path):
    """CameraSessionDriver cleans up `_active` when stream ends prematurely;
    CompanionSink.mark_unpaired() halts further offers."""
    st = PairingState.generate("https://diting-relay.ccy.dev")
    state_file = tmp_path / "comp.json"
    st.save(state_file)
    enqueued: list[dict] = []
    client = RelayClient(
        st.relay_url, st.channel, st.relay_token(), transport=lambda *a, **kw: (200, {}),
    )
    sink = CompanionSink(st, client, PushPolicy(), state_path=state_file)
    sink.offer_audit({"type": "camera_session", "phase": "started"})
    assert client.pending == 1

    import threading

    closed_evt = threading.Event()
    closed = {"n": 0}

    class _CrashingStream:
        def frames(self):
            yield {"fmt": "jpeg", "w": 64, "h": 48, "b64": "AA=="}
            raise RuntimeError("helper pipe broke")

        def close(self):
            closed["n"] += 1
            closed_evt.set()

    driver = CameraSessionDriver(sink, lambda **_kw: _CrashingStream())
    driver._start(datetime.now(timezone.utc), {})
    assert closed_evt.wait(timeout=2.0)
    assert driver._active is False
    assert driver._stream is None
    assert closed["n"] == 1

    sink.mark_unpaired()
    assert sink.is_unpaired() is True
    assert sink.offer_audit({"type": "camera_session", "phase": "stopped"}) is False
    assert enqueued == []


def test_ws_client_fragmented_text_and_bare_403_status():
    """ws_client reassembles fragmented RFC 6455 text frames and raises
    WSAuthError on HTTP/1.1 403 without a reason phrase."""
    def _server_frame(fin: bool, opcode: int, payload: bytes) -> bytes:
        b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
        return bytes([b0, len(payload)]) + payload

    async def _run():
        # Case 1: bare `HTTP/1.1 403\r\n` without reason phrase -> WSAuthError
        async def _reject_403(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 403\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()

        srv1 = await asyncio.start_server(_reject_403, "127.0.0.1", 0)
        port1 = srv1.sockets[0].getsockname()[1]
        async with srv1:
            with pytest.raises(WSAuthError):
                await run_ws_session(f"ws://127.0.0.1:{port1}/ws", {}, lambda _m: None)

        # Case 2: fragmented text message across OP_TEXT(FIN=0) + OP_CONT(FIN=1)
        received: list[dict] = []

        async def _frag_server(reader, writer):
            req = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
            key = ""
            for line in req.splitlines():
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = compute_accept_key(key)
            writer.write(
                f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
            )
            writer.write(_server_frame(False, OP_TEXT, b'{"kind":'))
            writer.write(_server_frame(True, OP_CONT, b'"unpair"}'))
            await writer.drain()
            await asyncio.sleep(0.05)
            writer.close()

        srv2 = await asyncio.start_server(_frag_server, "127.0.0.1", 0)
        port2 = srv2.sockets[0].getsockname()[1]
        async with srv2:
            await run_ws_session(f"ws://127.0.0.1:{port2}/ws", {}, received.append)
        assert received == [{"kind": "unpair"}]

    asyncio.run(_run())


def test_helper_malformed_json_and_or_none_zero_guards(monkeypatch):
    """_or_none_zero rejects bool/junk; camsnap & has_permission handle non-dict JSON."""
    assert _helper._or_none_zero(True) is None
    assert _helper._or_none_zero("bad") is None
    assert _helper._or_none_zero(0) is None
    assert _helper._or_none_zero(-55) == -55

    class _FakeProc:
        returncode = 0
        stdout = b"null"
        stderr = b""

    monkeypatch.setattr("subprocess.run", lambda *a, **kw: _FakeProc())
    frame, status = _helper.camsnap("/tmp/fake")
    assert frame is None and status == "error"
    assert _helper.has_permission("/tmp/fake") is False
