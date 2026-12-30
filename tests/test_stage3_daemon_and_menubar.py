"""Stage 3A tests — `diting daemon` lifecycle, PID+lstart lockfile verification,
TUI coexistence auto-mute, and unified `diting.app` Menu Bar bundle contracts."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from diting import cli, daemon, i18n
from diting import permission as perm
from diting.companion.state import PairingState
from diting.models import Connection
from diting.sessions import SessionStore

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeDaemonBackend:
    name = "fake-daemon"

    def get_connection(self) -> Connection:
        return Connection(
            ssid="HomeSentinel",
            bssid="aa:bb:cc:11:22:33",
            rssi_dbm=-52,
            noise_dbm=-92,
            tx_rate_mbps=600.0,
            channel=36,
            channel_width_mhz=80,
            channel_band="5 GHz",
            phy_mode="802.11ax",
            security="WPA3 Personal",
            mcs_index=9,
            nss=2,
            timestamp=datetime.now(timezone.utc),
            router_ip="192.168.1.1",
        )

    def get_scan_results(self):
        return []

    def permission_state(self) -> str:
        return "granted"


def test_daemon_lock_detects_live_external_process_and_rejects_stale_or_reused_pid(
    tmp_path: Path,
) -> None:
    # 1. Spawn a short-lived child holding a real live PID + lstart.
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        real_lstart = SessionStore._pid_start_time(child.pid)
        lock_file = daemon.daemon_lock_path(tmp_path)
        lock_file.write_text(
            json.dumps(
                {
                    "pid": child.pid,
                    "pid_start_time": real_lstart,
                    "started_at": "2026-12-30T00:00:00+00:00",
                    "scene": "home",
                    "version": "2.3.0",
                }
            ),
            encoding="utf-8",
        )

        running, info = daemon.is_daemon_running(tmp_path, exclude_self=True)
        assert running is True
        assert info is not None and info["pid"] == child.pid

        # Acquire from this process must fail while child holds a valid lock.
        with pytest.raises(daemon.DaemonError, match="already running"):
            daemon.acquire_daemon_lock(root=tmp_path)

        # 2. Mismatched pid_start_time (simulating PID reuse after crash) must be rejected.
        if real_lstart is not None:
            lock_file.write_text(
                json.dumps(
                    {
                        "pid": child.pid,
                        "pid_start_time": "Thu Jan  1 00:00:00 1970",
                        "started_at": "2026-12-30T00:00:00+00:00",
                    }
                ),
                encoding="utf-8",
            )
            running_reused, _ = daemon.is_daemon_running(tmp_path, exclude_self=True)
            assert running_reused is False
    finally:
        child.terminate()
        child.wait(timeout=5)

    # 3. Dead PID + stale daemon-status.json saying running=True must reconcile to running=False.
    daemon.write_daemon_status(
        {"running": True, "pid": child.pid, "ssid": "StaleSSID"},
        root=tmp_path,
    )
    lock_file.write_text(
        json.dumps({"pid": child.pid, "started_at": "2026-12-30T00:00:00+00:00"}),
        encoding="utf-8",
    )
    reconciled = daemon.read_daemon_status(tmp_path)
    assert reconciled["running"] is False
    assert reconciled["pid"] is None
    assert reconciled["ssid"] == "StaleSSID"


def test_render_and_install_launchd_plist_hermetic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agents_dir = tmp_path / "LaunchAgents"
    state_root = tmp_path / "state"
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))

    # Verify both source and frozen ProgramArguments shapes.
    assert daemon.build_daemon_argv(scene="home", frozen=False) == [
        sys.executable,
        "-m",
        "diting",
        "daemon",
        "run",
        "--scene",
        "home",
    ]
    assert daemon.build_daemon_argv(scene="office", frozen=True) == [
        sys.executable,
        "daemon",
        "run",
        "--scene",
        "office",
    ]

    res = daemon.install_launch_agent(
        scene="home",
        root=state_root,
        load_with_launchctl=False,
    )
    plist_path = Path(res["plist_path"])
    assert res["installed"] is True
    assert plist_path.is_file()

    doc = plistlib.loads(plist_path.read_bytes())
    assert doc["Label"] == "dev.ccy.diting.daemon"
    assert doc["RunAtLoad"] is True
    assert doc["KeepAlive"] is True
    assert doc["EnvironmentVariables"]["DITING_STATE_DIR"] == str(state_root)
    assert "daemon" in doc["ProgramArguments"] and "run" in doc["ProgramArguments"]

    unres = daemon.uninstall_launch_agent(
        root=state_root,
        unload_with_launchctl=False,
    )
    assert unres["uninstalled"] is True
    assert unres["had_plist"] is True
    assert not plist_path.exists()


def test_run_daemon_async_writes_private_status_and_releases_lock_on_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DITING_COMPANION", "0")
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)

    asyncio.run(
        daemon.run_daemon_async(
            scene="home",
            lan_active_probe=False,
            lan_upnp_fetch=False,
            duration_s=0.15,
            root=tmp_path,
            backend=_FakeDaemonBackend(),
        )
    )

    status_file = daemon.daemon_status_path(tmp_path)
    assert status_file.is_file()
    assert (status_file.stat().st_mode & 0o777) == 0o600
    assert not daemon.daemon_lock_path(tmp_path).exists()

    final_doc = json.loads(status_file.read_text(encoding="utf-8"))
    assert final_doc["running"] is False
    assert final_doc["scene"] == "home"


def test_cli_daemon_commands_json_and_zh_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))

    logs_dir = daemon.daemon_logs_dir(tmp_path)
    logs_dir.mkdir(parents=True)
    (logs_dir / "daemon.out.log").write_text("line-1\nline-2\n", encoding="utf-8")

    # JSON status
    cli._run_daemon_cmd(["status", "--json"], scene="home")
    st = json.loads(capsys.readouterr().out)
    assert st["running"] is False
    assert st["plist_installed"] is False

    # JSON logs tail
    cli._run_daemon_cmd(["logs", "-n", "1", "--json"], scene="home")
    lg = json.loads(capsys.readouterr().out)
    assert lg["stdout"] == ["line-2"]

    # Human status under ZH locale
    prev_lang = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        cli._run_daemon_cmd(["status"], scene="home")
        zh_out = capsys.readouterr().out
        assert "未运行" in zh_out and "未安装" in zh_out
    finally:
        i18n.set_lang(prev_lang)

    # Bounded `diting daemon run --duration 0.1s` via CLI dispatcher
    monkeypatch.setenv("DITING_COMPANION", "0")
    monkeypatch.setenv("DITING_LAN_ACTIVE_PROBE", "0")
    monkeypatch.setenv("DITING_LAN_UPNP_FETCH", "0")
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)
    monkeypatch.setattr(
        "diting.macos_backend.MacOSWiFiBackend",
        lambda *a, **kw: _FakeDaemonBackend(),
    )
    cli._run_daemon_cmd(["run", "--duration", "0.1s"], scene="home")
    assert daemon.daemon_status_path(tmp_path).is_file()
    capsys.readouterr()

    # Usage errors return code 2
    with pytest.raises(SystemExit) as ei:
        cli._run_daemon_cmd(["bogus-action", "--json"], scene="home")
    assert ei.value.code == 2
    err_doc = json.loads(capsys.readouterr().err)
    assert err_doc["code"] == 2


def test_tui_coexistence_suppresses_companion_sink_when_daemon_active(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from diting.network import NetworkInventory
    from diting.tui.app import DitingApp

    state_root = tmp_path / "state"
    state_root.mkdir()
    comp_path = state_root / "companion.json"
    PairingState.generate("https://diting-relay.example").save(comp_path)

    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_COMPANION_STATE", str(comp_path))
    monkeypatch.delenv("DITING_COMPANION", raising=False)

    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        daemon.daemon_lock_path(state_root).write_text(
            json.dumps(
                {
                    "pid": child.pid,
                    "pid_start_time": SessionStore._pid_start_time(child.pid),
                    "started_at": "2026-12-30T00:00:00+00:00",
                    "scene": "home",
                }
            ),
            encoding="utf-8",
        )
        app = DitingApp(
            _FakeDaemonBackend(),
            NetworkInventory(),
            ble_helper_path=None,
        )
        assert app._daemon_active is True
        # Companion sink, camera session driver, and persistent OutageStore MUST
        # stay disabled in TUI while the background daemon owns telemetry/logs!
        assert app._companion_sink is None
        assert app._camera_driver is None
        assert app._outage_tracker._store is None
        app._reload_companion()
        assert app._daemon_active is True
        assert app._companion_sink is None
        assert "daemon: active" in app._build_subtitle()

        prev = i18n.get_lang()
        try:
            i18n.set_lang("zh")
            assert "守护进程：运行中" in app._build_subtitle()
        finally:
            i18n.set_lang(prev)
    finally:
        child.terminate()
        child.wait(timeout=5)


def test_open_bundle_passes_new_instance_and_setup_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = tmp_path / "diting.app"
    binary = bundle / "Contents" / "MacOS" / "diting-app"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    captured: dict[str, list[str]] = {}

    def _fake_popen(argv, **_kwargs):
        captured["argv"] = list(argv)

        class _Stub:
            pid = 12345

        return _Stub()

    monkeypatch.setattr("diting.permission.subprocess.Popen", _fake_popen)
    assert perm.open_bundle(str(binary), lang="zh") is True
    assert captured["argv"] == [
        "/usr/bin/open",
        "-n",
        "--env",
        "DITING_LANG=zh",
        str(bundle.resolve()),
        "--args",
        "-AppleLanguages",
        "(zh-Hans)",
        "--setup",
    ]


def test_unified_diting_app_bundle_metadata_and_menubar_contracts() -> None:
    plist_bytes = (REPO_ROOT / "helper/Info.plist").read_bytes()
    plist = plistlib.loads(plist_bytes)
    assert plist["CFBundleExecutable"] == "diting-app"
    assert plist["CFBundleIdentifier"] == "dev.ccy.diting.desktop"
    assert plist["CFBundleName"] == "diting"
    assert plist["CFBundleDisplayName"] == "diting"
    assert plist["LSUIElement"] is True

    en_strings = (REPO_ROOT / "helper/Resources/en.lproj/InfoPlist.strings").read_text(
        encoding="utf-8"
    )
    zh_strings = (
        REPO_ROOT / "helper/Resources/zh-Hans.lproj/InfoPlist.strings"
    ).read_text(encoding="utf-8")
    assert '"CFBundleDisplayName" = "diting";' in en_strings
    assert '"CFBundleDisplayName" = "谛听";' in zh_strings

    menubar_swift = (
        REPO_ROOT / "helper/Sources/diting-tianer/MenuBarController.swift"
    ).read_text(encoding="utf-8")
    assert "flock(fd, LOCK_EX | LOCK_NB)" in menubar_swift
    assert "menubar.lock" in menubar_swift
    assert "NSStatusBar.system.statusItem" in menubar_swift
    assert "func menuWillOpen(" in menubar_swift
    assert "daemon-status.json" in menubar_swift
    assert "diting-companion.json" in menubar_swift
    assert 'obj["channel"]' in menubar_swift
    assert 'obj["link_state"]' in menubar_swift


@pytest.mark.parametrize(
    ("ssid", "has_conn", "expected_state", "expect_active_outage"),
    [
        ("HomeSentinel", True, "associated", False),
        (None, True, "associated", False),  # macOS Location TCC redaction
        (None, False, "disassociated", True),
    ],
)
def test_redacted_ssid_connection_reports_associated_without_phantom_outage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ssid: str | None,
    has_conn: bool,
    expected_state: str,
    expect_active_outage: bool,
) -> None:
    """Class-wide regression guard: when macOS Location Services redacts
    `Connection.ssid` to `None` while Wi-Fi is associated (`rssi_dbm=-47`,
    `router_ip='11.10.128.1'`), `CaptureEngine` MUST report `associated` and
    MUST NOT open a phantom `disassociated` episode in `OutageTracker`."""
    from diting.capture import CaptureEngine
    from diting.event_log import EventLogger
    from diting.network import NetworkInventory

    monkeypatch.setenv("DITING_COMPANION", "0")
    monkeypatch.setenv("DITING_CONFIG_DIR", str(tmp_path / "cfg"))

    class _RedactedBackend:
        name = "redacted-test"

        def get_connection(self) -> Connection | None:
            if not has_conn:
                return None
            return Connection(
                ssid=ssid,
                bssid=None if ssid is None else "aa:bb:cc:11:22:33",
                rssi_dbm=-47,
                noise_dbm=-92,
                tx_rate_mbps=600.0,
                channel=36,
                channel_width_mhz=80,
                channel_band="5 GHz",
                phy_mode="802.11ax",
                security="WPA3 Personal",
                mcs_index=9,
                nss=2,
                timestamp=datetime.now(timezone.utc),
                router_ip="11.10.128.1",
            )

        def get_scan_results(self):
            return []

        def permission_state(self) -> str:
            return "denied" if ssid is None else "granted"

    logger = EventLogger.to_path(tmp_path / "cap.jsonl")
    try:
        engine = CaptureEngine(
            _RedactedBackend(),
            NetworkInventory(),
            logger=logger,
            sensors={"wifi"},
            lan_active_probe=False,
            lan_upnp_fetch=False,
        )
        asyncio.run(engine.run(duration_s=0.15))
        snap = engine.snapshot_status()
        assert snap["link_state"] == expected_state
        assert engine._outage_tracker is not None
        assert ("wifi" in engine._outage_tracker._active) is expect_active_outage
    finally:
        logger.close()

    built_bin = REPO_ROOT / "helper/diting.app/Contents/MacOS/diting-app"
    if sys.platform == "darwin" and built_bin.is_file() and os.access(built_bin, os.X_OK):
        help_proc = subprocess.run(
            [str(built_bin), "--help"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert help_proc.returncode == 0
        assert "diting-app" in help_proc.stdout
        assert "--menubar" in help_proc.stdout
        assert "--setup" in help_proc.stdout

        bad_proc = subprocess.run(
            [str(built_bin), "--definitely-unknown-flag"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert bad_proc.returncode == 64
