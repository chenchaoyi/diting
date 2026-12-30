"""Wave 11 regression & contract tests — Swift helper lifecycle/build hardening
and Cloudflare relay security/reliability invariants."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_helper_build_script_syntax_and_atomic_relink_guards() -> None:
    build_sh = REPO_ROOT / "helper/build.sh"
    proc = subprocess.run(["bash", "-n", str(build_sh)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    text = build_sh.read_text(encoding="utf-8")
    assert "[ Info.plist -nt \"$BIN_PATH\" ]" in text
    assert 'STAGE="${BUNDLE}.tmp.$$"' in text
    assert "trap cleanup_stage EXIT" in text


def test_swift_helper_wave11_contracts() -> None:
    cam = (REPO_ROOT / "helper/Sources/diting-tianer/CameraCommands.swift").read_text()
    assert "configureBestCameraPreset(" in cam
    assert "AVCaptureSessionRuntimeError" in cam
    assert "AVCaptureDeviceWasDisconnected" in cam
    assert "systemUptime" in cam
    assert "applyRequestedDownscale(" in cam

    disclaim = (REPO_ROOT / "helper/Sources/diting-tianer/Disclaim.swift").read_text()
    assert "POSIX_SPAWN_SETSIGMASK" in disclaim
    assert "sigprocmask(SIG_BLOCK" in disclaim
    assert "Bundle.main.executablePath" in disclaim
    assert "if wr < 0" in disclaim
    assert 'hasPrefix("zh")' in disclaim

    ble_swift = (REPO_ROOT / "helper/Sources/diting-tianer/BLEScan.swift").read_text()
    assert ble_swift.count("connectedTimer?.cancel()") >= 2

    status = (REPO_ROOT / "helper/Sources/diting-tianer/StatusAndNotify.swift").read_text()
    assert "$0.isFinite && $0 >= 0" in status

    app_del = (REPO_ROOT / "helper/Sources/diting-tianer/AppDelegate.swift").read_text()
    assert "locationManager.stopUpdatingLocation()" in app_del
    assert "CLLocationManager.locationServicesEnabled()" in app_del
    assert ".poweredOff:" in app_del

    main_swift = (REPO_ROOT / "helper/Sources/diting-tianer/AppEntry.swift").read_text()
    assert "isKnownCocoaGUIFlag(" in main_swift
    assert 'hasPrefix("-psn_")' in main_swift


def test_relay_migration_0006_adds_prune_indexes() -> None:
    mig = REPO_ROOT / "relay/migrations/0006_prune_indexes.sql"
    assert mig.is_file()
    sql = mig.read_text(encoding="utf-8")
    assert "idx_presence_last_seen" in sql
    assert "idx_push_devices_updated" in sql
    assert "idx_envelopes_channel_expiry" in sql
