"""Regression & class-wide guards for the v3 six-surface comprehensive self-audit.

Covers:
1. End-to-end `CameraSessionDriver.tick()` dispatch of all `FEEDBACK_COMMANDS` &
   `CONTROL_COMMANDS` outside `driver._lock` (with immediate ack/result flush).
2. `CaptureEngine.reconcile_companion()` live pair / channel-rotate / unpair hot-reload.
3. `DesktopStatusThrottle` change-driven immediate emit + 300s steady-state dedup.
4. Dynamic `diting daemon install/start` `--scene` preservation, TCC-redacted
   `WPA2 Enterprise` / `gateway_mac` scene auto-detection, and truthful stopped
   vs redacted-associated `diting daemon status`.
5. `fcntl.flock` `daemon.lock` mutual exclusion & `install_launch_agent` handoff.
6. Cross-process `FamiliarityStore.flush()` merge (no TUI/daemon split-brain clobber).
7. `OutageTracker` disassociation cleanup & `summarize_outages` interval union.
8. CIDR-aware (`/22` + `/32` gateway) fail-closed `lan_actions.py` & `LANDetailScreen`.
9. Finite (`nan`/`inf`/bounds) CLI validation on `outages --days` and `daemon --duration`,
   plus `conftest.py` `DITING_OUTAGE_LOG` host isolation.
10. Swift `HelperAppDelegate` multi-open TCC re-entry & `MenuBarController` contracts.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from diting import cli, daemon
from diting.capture import CaptureEngine
from diting.companion import runtime as cruntime
from diting.companion.camera import CameraSessionDriver
from diting.companion.lan_bridge import LanSnapshotThrottle
from diting.companion.protocol.events_schema import validate_event
from diting.companion.protocol.messages import CONTROL_COMMANDS, FEEDBACK_COMMANDS
from diting.companion.state import PairingState
from diting.event_log import EventLogger
from diting.familiarity import FamiliarityStore
from diting.lan import LANInventoryPoller
from diting.lan_actions import is_ip_in_active_private_lan, scan_common_ports
from diting.models import Connection
from diting.network import NetworkInventory
from diting.outage_log import OutageRecord, OutageTracker, default_outage_log_path, summarize_outages

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeControlSink:
    def __init__(self, commands: list[dict[str, Any]]) -> None:
        self._commands = list(commands)
        self.camera_enabled = False
        self.silent_events: list[dict[str, Any]] = []
        self.flush_calls = 0

    def drain_commands(self) -> list[dict[str, Any]]:
        out = list(self._commands)
        self._commands.clear()
        return out

    def send_frame(self, frame: dict[str, Any]) -> int:
        return 1

    def offer_silent(self, payload: dict[str, Any]) -> bool:
        validate_event(payload)
        self.silent_events.append(payload)
        return True

    def flush(self, batch_size: int = 16, *, deadline_s: float | None = None) -> int:
        self.flush_calls += 1
        return len(self.silent_events)


@pytest.mark.parametrize(
    ("cmd_name", "args"),
    [
        ("familiarity.trust", {"key": "lan:aa:bb:cc:dd:ee:01"}),
        ("alert.mute", {"target": "evil_twin", "duration_s": 3600}),
        ("lan.refresh", {}),
        ("lan.wol", {"mac": "aa:bb:cc:dd:ee:02"}),
        ("device.alias", {"mac": "aa:bb:cc:dd:ee:03", "alias": "Living Room Apple TV", "trust_state": "confirmed"}),
        ("checkup.run", {}),
        ("lan.port_scan", {"ip": "192.168.10.25"}),
    ],
)
def test_camera_driver_dispatches_all_v4_commands_outside_stream_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cmd_name: str,
    args: dict[str, Any],
) -> None:
    assert (FEEDBACK_COMMANDS | CONTROL_COMMANDS) == {
        "familiarity.trust",
        "alert.mute",
        "lan.refresh",
        "lan.wol",
        "device.alias",
        "checkup.run",
        "lan.port_scan",
    }
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    exp = (now + timedelta(minutes=2)).isoformat()
    cmd = {"cmd_id": f"cmd-{cmd_name}", "cmd": cmd_name, "exp": exp, "args": args}
    sink = _FakeControlSink([cmd])
    fam = FamiliarityStore(tmp_path / "fam.json")
    throttle = LanSnapshotThrottle()
    # Pre-arm throttle so we prove `lan.refresh` / `device.alias` resets it.
    throttle.maybe_publish(
        sink,
        {
            "ts": now.isoformat(),
            "type": "lan_snapshot",
            "subnet": "192.168.10.0/24",
            "gateway_ip": "192.168.10.1",
            "hosts": [{"ip": "192.168.10.25", "mac": "aa:bb:cc:dd:ee:03"}],
        },
    )
    sink.silent_events.clear()

    lock_free_observed: list[bool] = []
    refreshed: list[bool] = []
    dirty_notified: list[bool] = []

    monkeypatch.setattr("diting.lan_actions.send_wol", lambda mac: b"\xff" * 102)

    async def _fake_scan_ports(ip: str, *, allowed_subnet: str | None, **_: Any):
        from diting.lan_actions import OpenPort

        return [OpenPort(port=22, service="SSH"), OpenPort(port=443, service="HTTPS")]

    monkeypatch.setattr("diting.lan_actions.scan_common_ports", _fake_scan_ports)

    driver_holder: list[CameraSessionDriver] = []

    def _check_other_thread_can_lock() -> bool:
        import threading

        drv = driver_holder[0]
        acquired = [False]

        def _probe() -> None:
            got = drv._lock.acquire(blocking=False)
            acquired[0] = got
            if got:
                drv._lock.release()

        t_worker = threading.Thread(target=_probe)
        t_worker.start()
        t_worker.join(timeout=1.0)
        return acquired[0]

    def _on_refresh() -> None:
        lock_free_observed.append(_check_other_thread_can_lock())
        throttle.force_next()
        refreshed.append(True)

    def _on_dirty() -> None:
        throttle.force_next()
        dirty_notified.append(True)

    def _on_checkup(cid: str) -> dict[str, Any]:
        lock_free_observed.append(_check_other_thread_can_lock())
        return cruntime.build_checkup_result_payload(
            ok=True,
            score=96,
            checks=[{"id": "lan_cameras", "label": "LAN", "status": "ok", "detail": "0 findings"}],
            ssid="OfficeNet",
            scene="office",
            summary="All clear",
            camera_findings=[],
            cmd_id=cid,
            now=now,
        )

    inner_handler = cruntime.make_feedback_handler(
        fam,
        sink=sink,
        active_subnet_provider=lambda: "192.168.10.0/24",
        on_lan_refresh=_on_refresh,
        on_lan_dirty=_on_dirty,
        on_checkup_run=_on_checkup,
    )

    def _wrapped(c: dict[str, Any]) -> None:
        lock_free_observed.append(_check_other_thread_can_lock())
        assert inner_handler is not None
        inner_handler(c)

    driver = CameraSessionDriver(
        sink,
        lambda **_kw: None,
        now=lambda: now,
        on_command=_wrapped,
        camera_allowed=lambda: False,
    )
    driver_holder.append(driver)
    driver.tick()

    assert lock_free_observed and all(lock_free_observed), (
        f"CameraSessionDriver held _lock while executing {cmd_name}"
    )
    acks = [e for e in sink.silent_events if e.get("type") == "command_ack"]
    assert len(acks) == 1
    assert acks[0]["cmd"] == cmd_name
    assert acks[0]["cmd_id"] == f"cmd-{cmd_name}"
    assert acks[0]["ok"] is True
    assert sink.flush_calls >= 1

    if cmd_name == "checkup.run":
        results = [e for e in sink.silent_events if e.get("type") == "checkup_result"]
        assert len(results) == 1
        assert results[0]["score"] == 96
        assert results[0]["cmd_id"] == "cmd-checkup.run"
    elif cmd_name == "lan.port_scan":
        assert acks[0]["detail"]["open_ports"] == [
            {"port": 22, "service": "SSH"},
            {"port": 443, "service": "HTTPS"},
        ]
    elif cmd_name == "lan.refresh":
        assert refreshed == [True]
        assert throttle._last_sent_at is None
    elif cmd_name == "device.alias":
        assert fam.alias_for("lan:aa:bb:cc:dd:ee:03") == "Living Room Apple TV"
        assert fam.trust_state_for("lan:aa:bb:cc:dd:ee:03") == "confirmed"
        assert dirty_notified == [True]


def test_capture_engine_hot_reloads_companion_on_pair_rotate_and_unpair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comp_file = tmp_path / "diting-companion.json"
    monkeypatch.delenv("DITING_COMPANION", raising=False)
    monkeypatch.setenv("DITING_COMPANION_STATE", str(comp_file))
    monkeypatch.setenv("DITING_FAMILIARITY_STORE", str(tmp_path / "fam.json"))

    class _IdleBackend:
        name = "idle"

        def get_connection(self):
            return None

        def get_scan_results(self):
            return []

        def permission_state(self):
            return "granted"

    async def _exercise() -> None:
        logger = EventLogger.to_path(tmp_path / "events.jsonl")
        engine = CaptureEngine(
            _IdleBackend(),
            NetworkInventory(),
            logger=logger,
            sensors=frozenset(),
        )
        engine._setup()
        try:
            assert engine._companion_sink is None

            # 1. Pair while running -> hot-attaches channel-alpha.
            st_a = PairingState.generate(relay_url="https://relay.invalid")
            st_a.channel = "a" * 32
            st_a.save(comp_file)
            changed = await engine.reconcile_companion()
            assert changed is True
            assert engine._companion_sink is not None
            assert engine._companion_channel == "a" * 32
            assert await engine.reconcile_companion() is False

            # 2. Re-pair to channel-beta -> tears down alpha and attaches beta.
            st_b = PairingState.generate(relay_url="https://relay.invalid")
            st_b.channel = "b" * 32
            st_b.save(comp_file)
            changed_rot = await engine.reconcile_companion()
            assert changed_rot is True
            assert engine._companion_sink is not None
            assert engine._companion_channel == "b" * 32

            # 3. Unpair -> detaches sink cleanly.
            comp_file.unlink()
            changed_unpair = await engine.reconcile_companion()
            assert changed_unpair is True
            assert engine._companion_sink is None
            assert engine._companion_channel is None
        finally:
            await engine._teardown()

    asyncio.run(_exercise())


def test_desktop_status_throttle_deduplicates_steady_state_and_emits_transitions() -> None:
    clock = [100.0]
    throttle = cruntime.DesktopStatusThrottle(
        steady_interval_s=300.0,
        min_change_gap_s=5.0,
        ble_delta_threshold=5,
        monotonic=lambda: clock[0],
    )

    def _status(**overrides: Any) -> dict[str, Any]:
        base = dict(
            online=True,
            link_state="associated",
            scene="office",
            lan_count=12,
            ble_count=20,
            camera_enabled=False,
            ssid="CorpWiFi",
            bssid="11:22:33:44:55:66",
            daemon_active=True,
            recent_outages=0,
        )
        base.update(overrides)
        return cruntime.build_desktop_status_payload(**base)

    # Initial emit fires immediately.
    assert throttle.should_emit(_status()) is True
    # Unchanged 30s polls are suppressed until 300s steady interval.
    for dt in (5.0, 30.0, 120.0, 299.0):
        clock[0] = 100.0 + dt
        assert throttle.should_emit(_status(ble_count=22)) is False
    clock[0] = 400.0
    assert throttle.should_emit(_status()) is True

    # Structural change (SSID/link_state/camera/online=False) emits immediately (<5s).
    clock[0] = 401.0
    assert throttle.should_emit(_status(camera_enabled=True)) is True
    clock[0] = 402.0
    assert throttle.should_emit(_status(camera_enabled=True, online=False)) is True

    # Inventory count shift respects 5s min_change_gap_s.
    clock[0] = 404.0
    assert throttle.should_emit(_status(camera_enabled=True, online=False, lan_count=15)) is False
    clock[0] = 407.5
    assert throttle.should_emit(_status(camera_enabled=True, online=False, lan_count=15)) is True


def test_daemon_cli_preserves_dynamic_scene_and_redacted_enterprise_detection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))
    monkeypatch.delenv("DITING_SCENE", raising=False)
    monkeypatch.delenv("DITING_SCENES_FILE", raising=False)

    # 1. `diting daemon install` without `--scene` must NOT bake `--scene` into plist.
    monkeypatch.setattr(daemon, "_run_launchctl", lambda _args: (0, ""))
    monkeypatch.setattr(sys, "argv", ["diting", "daemon", "install", "--json"])
    cli.main()
    res = json.loads(capsys.readouterr().out)
    plist_doc = plistlib.loads(Path(res["plist_path"]).read_bytes())
    assert "--scene" not in plist_doc["ProgramArguments"]
    assert str(Path.home() / ".local" / "bin") in plist_doc["EnvironmentVariables"]["PATH"]

    # Explicit `--scene office` IS preserved when requested.
    monkeypatch.setattr(sys, "argv", ["diting", "--scene", "office", "daemon", "install", "--json"])
    cli.main()
    res2 = json.loads(capsys.readouterr().out)
    plist_doc2 = plistlib.loads(Path(res2["plist_path"]).read_bytes())
    assert "--scene" in plist_doc2["ProgramArguments"]
    assert "office" in plist_doc2["ProgramArguments"]

    # 2. TCC-redacted SSID (`ssid=None`) on WPA2 Enterprise auto-detects `office`!
    class _RedactedEnterpriseBackend:
        def get_connection(self):
            return Connection(
                ssid=None,
                bssid=None,
                rssi_dbm=-48,
                noise_dbm=-92,
                tx_rate_mbps=576.5,
                channel=149,
                channel_width_mhz=80,
                channel_band="5 GHz",
                phy_mode="802.11ax",
                security="WPA2 Enterprise",
                mcs_index=7,
                nss=2,
                timestamp=datetime.now(timezone.utc),
                router_ip="11.10.128.1",
            )

        def get_scan_results(self):
            return []

    monkeypatch.setattr(
        "diting.macos_backend.MacOSWiFiBackend",
        lambda *a, **kw: _RedactedEnterpriseBackend(),
    )
    sc, src, banner = cli._resolve_scene_at_startup(None)
    assert sc == "office"
    assert src == "auto"
    assert banner is not None and "WPA2 Enterprise" in banner

    # 3. TCC-redacted SSID on WPA2 Personal with sparse scan falls quietly to default home.
    class _RedactedHomeBackend:
        def get_connection(self):
            return Connection(
                ssid=None,
                bssid=None,
                rssi_dbm=-55,
                noise_dbm=-90,
                tx_rate_mbps=300.0,
                channel=6,
                channel_width_mhz=20,
                channel_band="2.4 GHz",
                phy_mode="802.11n",
                security="WPA2 Personal",
                mcs_index=None,
                nss=None,
                timestamp=datetime.now(timezone.utc),
                router_ip="192.168.1.1",
            )

        def get_scan_results(self):
            return []

    monkeypatch.setattr(
        "diting.macos_backend.MacOSWiFiBackend",
        lambda *a, **kw: _RedactedHomeBackend(),
    )
    sc_h, src_h, banner_h = cli._resolve_scene_at_startup(None)
    assert (sc_h, src_h, banner_h) == ("home", "default", None)

    # 4. `diting daemon status` hides stale Wi-Fi when stopped, shows `(SSID hidden)` when running.
    daemon.write_daemon_status(
        {"running": False, "ssid": "StaleCafeWiFi", "lan_count": 9, "ble_count": 4},
        root=tmp_path,
    )
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["diting", "daemon", "status"])
    cli.main()
    stopped_out = capsys.readouterr().out
    assert "StaleCafeWiFi" not in stopped_out

    monkeypatch.setattr(
        daemon,
        "read_daemon_status",
        lambda: {
            "running": True,
            "pid": 4242,
            "plist_installed": True,
            "link_state": "associated",
            "ssid": None,
            "lan_count": 7,
            "ble_count": 19,
        },
    )
    monkeypatch.setattr(sys, "argv", ["diting", "--lang", "zh", "daemon", "status"])
    cli.main()
    zh_running_out = capsys.readouterr().out
    assert "名称受定位权限保护" in zh_running_out
    assert "LAN: 7" in zh_running_out


def test_daemon_flock_prevents_concurrent_race_and_install_stops_detached(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Hold `daemon.flock` from a real child process with NO `daemon.lock` written yet
    # (simulating the exact TOCTOU window between two concurrent daemon boots).
    flock_path = daemon.daemon_flock_path(tmp_path)
    ready_file = tmp_path / "held"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import fcntl, os, pathlib, sys, time\n"
                "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600)\n"
                "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "pathlib.Path(sys.argv[2]).write_text('ok')\n"
                "time.sleep(10)\n"
            ),
            str(flock_path),
            str(ready_file),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(50):
            if ready_file.exists():
                break
            import time

            time.sleep(0.02)
        assert ready_file.exists()
        with pytest.raises(daemon.DaemonError, match="already running"):
            daemon.acquire_daemon_lock(root=tmp_path)
    finally:
        child.terminate()
        child.wait(timeout=5)

    # Verify `install_launch_agent` stops any unmanaged detached daemon before `bootstrap`.
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))
    events: list[str] = []
    monkeypatch.setattr(
        daemon,
        "stop_daemon",
        lambda **kw: events.append(f"stop(use_launchctl={kw.get('use_launchctl')})") or {"stopped": True},
    )
    monkeypatch.setattr(
        daemon,
        "_run_launchctl",
        lambda args: events.append(f"launchctl:{args[0]}") or (0, ""),
    )
    res = daemon.install_launch_agent(root=tmp_path, load_with_launchctl=True)
    assert res["loaded"] is True
    assert events == [
        "launchctl:bootout",
        "stop(use_launchctl=False)",
        "launchctl:bootstrap",
    ]


def test_familiarity_store_cross_process_flush_merges_peer_aliases_and_trust(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "diting-familiarity.json"
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

    daemon_store = FamiliarityStore(store_path)
    tui_store = FamiliarityStore(store_path)

    # 1. Daemon receives mobile `device.alias` and flushes to disk.
    daemon_store.set_alias("lan:11:22:33:44:55:01", "Home NAS", now=now)
    daemon_store.set_trust_state("lan:11:22:33:44:55:01", "confirmed", now=now)
    daemon_store.flush(now)

    # 2. TUI reads alias live from disk and modifies a DIFFERENT host's trust state.
    assert tui_store.alias_for("lan:11:22:33:44:55:01") == "Home NAS"
    tui_store.set_trust_state("lan:11:22:33:44:55:02", "suspicious", now=now + timedelta(seconds=5))
    tui_store.flush(now + timedelta(seconds=5))

    # 3. Daemon runs its periodic 60s flush with sightings — MUST NOT clobber TUI's edit!
    daemon_store.observe_seen("ble:aabbccddeeff0011", "ble", now + timedelta(seconds=10))
    daemon_store.flush(now + timedelta(seconds=10))

    reloaded = FamiliarityStore(store_path)
    assert reloaded.alias_for("lan:11:22:33:44:55:01") == "Home NAS"
    assert reloaded.trust_state_for("lan:11:22:33:44:55:01") == "confirmed"
    assert reloaded.trust_state_for("lan:11:22:33:44:55:02") == "suspicious"


def test_outage_tracker_disassociation_clears_pending_probes_and_union_downtime() -> None:
    tracker = OutageTracker(loss_threshold=3)
    t0 = datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc)

    # 3 failed router + wan pings right as Wi-Fi drops before CoreWLAN notices.
    for i in range(3):
        tracker.observe_sample(target="router", lost=True, ts=t0 + timedelta(seconds=i))
        tracker.observe_sample(target="wan", lost=True, ts=t0 + timedelta(seconds=i))
    assert set(tracker.active_targets) == {"router", "wan"}

    # Wi-Fi disassociates, laptop sleeps 2 hours, then reconnects.
    tracker.observe_link_state(state="disassociated", ts=t0 + timedelta(seconds=3))
    assert tracker.active_targets == ("wifi",)
    rec = tracker.observe_link_state(state="associated", ts=t0 + timedelta(hours=2, seconds=3))
    assert rec is not None and rec.target == "wifi"
    tracker.observe_sample(target="router", lost=False, ts=t0 + timedelta(hours=2, seconds=4))
    tracker.observe_sample(target="wan", lost=False, ts=t0 + timedelta(hours=2, seconds=4))
    assert [r.target for r in tracker.session_records] == ["wifi"]

    # Overlapping router [0s..60s] and wan [15s..75s] must union to 75s, NOT 120s.
    overlapping = [
        OutageRecord(
            started_at=t0.isoformat(),
            ended_at=(t0 + timedelta(seconds=60)).isoformat(),
            duration_s=60.0,
            target="router",
            cause="loss_burst",
            peak_loss_pct=100.0,
        ),
        OutageRecord(
            started_at=(t0 + timedelta(seconds=15)).isoformat(),
            ended_at=(t0 + timedelta(seconds=75)).isoformat(),
            duration_s=60.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
        ),
    ]
    summary = summarize_outages(overlapping, days=1.0, now=t0 + timedelta(hours=1))
    assert summary["count"] == 2
    assert summary["total_downtime_s"] == 75.0


@pytest.mark.parametrize(
    ("allowed", "target", "expected"),
    [
        ("10.20.0.0/22", "10.20.3.99", True),
        ("10.20.0.0/22", "10.20.4.1", False),
        ("10.20.5.0/24,10.20.0.1/32", "10.20.5.42", True),
        ("10.20.5.0/24,10.20.0.1/32", "10.20.0.1", True),
        ("10.20.5.0/24,10.20.0.1/32", "10.20.0.55", False),
        (None, "192.168.1.10", False),
        ("", "192.168.1.10", False),
        ("8.8.8.0/24", "8.8.8.8", False),
    ],
)
def test_lan_actions_cidr_wide_subnet_and_fail_closed_none(
    allowed: str | None,
    target: str,
    expected: bool,
) -> None:
    assert is_ip_in_active_private_lan(target, allowed) is expected
    if not expected:
        with pytest.raises(ValueError, match="port scan refused"):
            asyncio.run(scan_common_ports(target, allowed_subnet=allowed, ports=(80,)))


def test_lan_inventory_poller_force_now_wakes_across_threads() -> None:
    poller = LANInventoryPoller(
        connection_provider=lambda: None,
        active_probe_enabled=False,
        upnp_fetch_enabled=False,
    )

    async def _run() -> bool:
        poller._loop = asyncio.get_running_loop()
        poller._sweep_wakeup = asyncio.Event()
        import threading

        worker = threading.Thread(target=poller.force_now)
        worker.start()
        worker.join(timeout=1.0)
        await asyncio.wait_for(poller._sweep_wakeup.wait(), timeout=1.0)
        return poller._sweep_wakeup.is_set()

    assert asyncio.run(_run()) is True


@pytest.mark.parametrize("bad_val", ["nan", "inf", "-inf", "-3", "0", "999999"])
def test_cli_outages_days_and_daemon_duration_reject_nonfinite_and_out_of_range(
    bad_val: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["diting", "outages", "--days", bad_val, "--json"])
    with pytest.raises(SystemExit) as exc1:
        cli.main()
    assert exc1.value.code == 2
    capsys.readouterr()

    if bad_val != "999999":
        monkeypatch.setattr(
            sys, "argv", ["diting", "daemon", "run", "--duration", bad_val, "--json"]
        )
        with pytest.raises(SystemExit) as exc2:
            cli.main()
        assert exc2.value.code == 2
        capsys.readouterr()

    # Also verify conftest isolates default_outage_log_path away from real ~/.config.
    assert not str(default_outage_log_path()).startswith(str(Path.home() / ".config"))


def test_swift_onboarding_reentry_and_menubar_stopped_daemon_contracts() -> None:
    app_del = (
        REPO_ROOT / "helper/Sources/diting-tianer/AppDelegate.swift"
    ).read_text(encoding="utf-8")
    menubar = (
        REPO_ROOT / "helper/Sources/diting-tianer/MenuBarController.swift"
    ).read_text(encoding="utf-8")

    assert "windowGeneration" in app_del
    assert "locationManager = CLLocationManager()" in app_del
    assert "if initialStatus != .notDetermined" in app_del
    assert "self.windowGeneration == scheduledGeneration" in app_del

    assert "|| errno == EPERM" not in menubar
    assert 'dir.appendingPathComponent("daemon.flock")' in menubar
    assert "if snap.daemonRunning {" in menubar
    assert "snap.companionPaired = false" in menubar
    assert "libexec/diting/diting" in menubar
