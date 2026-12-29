"""Wave 8 regression tests — helper process-group timeout cleanup,
associate DITING_LANG propagation, Swift signal cleanup contract, and
en/zh-Hans InfoPlist.strings NSCameraUsageDescription parity."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from diting import _helper, i18n

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_run_helper_subprocess_delivers_sigterm_on_timeout_for_cleanup(tmp_path: Path) -> None:
    """When a real helper subprocess times out, _run_helper_subprocess() must
    deliver SIGTERM to its process group before escalating to SIGKILL so the
    child can run its cleanup handler."""
    marker = tmp_path / "sigterm_handled.txt"
    script = (
        "import signal, sys, time\n"
        f"marker = {str(marker)!r}\n"
        "def _on_term(_s, _f):\n"
        "    with open(marker, 'w') as fh:\n"
        "        fh.write('cleaned')\n"
        "    sys.exit(143)\n"
        "signal.signal(signal.SIGTERM, _on_term)\n"
        "time.sleep(30)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        _helper._run_helper_subprocess([sys.executable, "-c", script], timeout=0.25)
    assert marker.is_file() and marker.read_text() == "cleaned"


def test_run_helper_subprocess_escalates_to_sigkill_when_sigterm_ignored() -> None:
    """If a timed-out helper ignores SIGTERM, _run_helper_subprocess() still
    reaps it via SIGKILL rather than hanging indefinitely."""
    script = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "time.sleep(30)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        _helper._run_helper_subprocess([sys.executable, "-c", script], timeout=0.2)


def test_associate_forwards_active_diting_lang_in_env() -> None:
    captured: dict = {}

    class _Proc:
        stdout = json.dumps({"schema": 1, "ok": True, "bssid": "aa:bb:cc:dd:ee:ff", "keychain_saved": False}).encode()
        stderr = b""
        returncode = 0

    def _spy(argv, **kwargs):
        captured["env"] = kwargs.get("env")
        return _Proc()

    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        with patch("diting._helper.subprocess.run", side_effect=_spy):
            res = _helper.associate("/fake/binary", "OfficeWiFi")
        assert res.ok is True
        assert isinstance(captured["env"], dict)
        assert captured["env"].get("DITING_LANG") == "zh"
    finally:
        i18n.set_lang(prev)


def test_helper_lproj_strings_define_camera_usage_description() -> None:
    """Both en.lproj and zh-Hans.lproj InfoPlist.strings must define
    NSCameraUsageDescription because macOS does not fall back to Info.plist
    when an .lproj strings file is present."""
    for rel in (
        "helper/Resources/en.lproj/InfoPlist.strings",
        "helper/Resources/zh-Hans.lproj/InfoPlist.strings",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert '"NSCameraUsageDescription"' in text, f"missing NSCameraUsageDescription in {rel}"


def test_swift_outer_wrappers_trap_sigterm_and_sweep_stale_temp_files() -> None:
    """Contract check: both WiFiScan.swift and WiFiAssociate.swift route their
    `/usr/bin/open` launch tasks through runLaunchTaskWithSignalCleanup and
    opportunistically sweep stale temp handoff files."""
    wifi_scan = (
        REPO_ROOT / "helper/Sources/diting-tianer/WiFiScan.swift"
    ).read_text(encoding="utf-8")
    wifi_assoc = (
        REPO_ROOT / "helper/Sources/diting-tianer/WiFiAssociate.swift"
    ).read_text(encoding="utf-8")
    assert "func runLaunchTaskWithSignalCleanup" in wifi_scan
    assert "DispatchSource.makeSignalSource" in wifi_scan
    assert "func sweepStaleHelperTempFiles" in wifi_scan
    assert wifi_scan.count("runLaunchTaskWithSignalCleanup(") >= 2
    assert "runLaunchTaskWithSignalCleanup(" in wifi_assoc
    assert "sweepStaleHelperTempFiles(" in wifi_assoc
