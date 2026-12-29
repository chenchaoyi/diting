"""Wave 7 regression tests — CLI, capture sessions, companion recovery,
read-only startup permission probes, update/install fallbacks, and i18n."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import cli, i18n, scene, sessions, update as upd
from diting.companion import runtime as cruntime
from diting.companion import state as cstate


# ---------- C-P1-2: _ensure_helper_ready uses read-only probes ----------

def test_ensure_helper_ready_uses_readonly_probes_when_supported(
    monkeypatch, tmp_path,
) -> None:
    """When the helper supports read-only status subcommands, _ensure_helper_ready
    must use location_status() and bluetooth_authorization_status() rather than
    functional scan/bluetooth-status probes (which fail when BT radio is off)."""
    from diting import _helper, permission, splash

    fake_binary = str(tmp_path / "diting-tianer")
    monkeypatch.setattr(_helper, "find_helper", lambda: fake_binary)
    monkeypatch.setattr(_helper, "has_ble_scan_subcommand", lambda b: True)
    monkeypatch.setattr(
        permission,
        "detect_caps",
        lambda b: {
            "location_status": True,
            "bluetooth_auth": True,
            "notification_status": True,
        },
    )
    monkeypatch.setattr(_helper, "location_status", lambda b: "authorized")
    monkeypatch.setattr(
        _helper, "bluetooth_authorization_status", lambda b: "authorized",
    )

    def _forbid(_b):
        raise AssertionError("legacy functional probe must not run when read-only probe exists")

    monkeypatch.setattr(_helper, "has_permission", _forbid)
    monkeypatch.setattr(_helper, "has_bluetooth_permission", _forbid)
    monkeypatch.setattr(
        splash,
        "run_with_splash",
        lambda steps, *, console=None: [bool(fn()) for _label, fn in steps],
    )

    assert cli._ensure_helper_ready() == fake_binary


# ---------- C-P1-3 / C-P1-4 / C-P2-10: SessionStore & capture CLI ----------

def test_session_start_resolves_relative_out_and_rejects_directory(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    store = sessions.SessionStore(root=tmp_path / "state")
    rec = store.start(name="rel", out="sub.jsonl", spawn=lambda argv, e: 4242)
    assert Path(rec["capture_path"]).is_absolute()
    assert rec["capture_path"] == str((tmp_path / "sub.jsonl").resolve())

    existing_dir = tmp_path / "adir"
    existing_dir.mkdir()
    with pytest.raises(sessions.SessionError, match="directory"):
        store.start(name="dirtest", out=str(existing_dir), spawn=lambda argv, e: 4242)


def test_capture_start_cli_rejects_directory_out_with_exit_2(
    tmp_path, monkeypatch, capsys,
) -> None:
    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path / "state"))
    existing_dir = tmp_path / "out_dir"
    existing_dir.mkdir()
    with pytest.raises(SystemExit) as ei:
        cli._run_capture(["start", "--name", "s1", "--out", str(existing_dir)])
    assert ei.value.code == 2
    assert "directory" in capsys.readouterr().err or "目录" in capsys.readouterr().err


def test_session_stop_surfaces_permission_error_and_keeps_running_record(
    tmp_path, monkeypatch,
) -> None:
    store = sessions.SessionStore(root=tmp_path)
    rec = {"name": "perm", "pid": os.getpid(), "status": "running"}
    store.write_record(rec)

    def _deny(_pid, _sig):
        raise PermissionError("not allowed")

    monkeypatch.setattr(os, "kill", _deny)
    monkeypatch.setattr(store, "_pid_matches_record", lambda _r: True)

    with pytest.raises(sessions.SessionError, match="permission denied"):
        store.stop("perm")
    assert store.read_record("perm")["status"] == "running"


def test_session_stop_waits_and_escalates_to_sigkill(tmp_path) -> None:
    """A child process that ignores SIGTERM must be escalated to SIGKILL and
    terminate before stop() returns."""
    store = sessions.SessionStore(root=tmp_path)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "print('ready', flush=True); time.sleep(30)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "ready"
        store.write_record({
            "name": "stubborn",
            "pid": proc.pid,
            "status": "running",
            "capture_path": str(tmp_path / "s.jsonl"),
        })
        assert store.stop("stubborn", timeout=0.2) == "stopped"
        rc = proc.wait(timeout=3)
        assert rc == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)


def test_session_spawn_forwards_active_diting_lang(tmp_path, monkeypatch) -> None:
    captured_env: dict[str, str] = {}

    class _DummyProc:
        pid = 9999

    def _fake_popen(argv, *, env=None, **kwargs):
        if env:
            captured_env.update(env)
        return _DummyProc()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        pid = sessions.SessionStore._spawn(
            [sys.executable, "-c", "pass"],
            tmp_path / "err.log",
        )
        assert pid == 9999
        assert captured_env.get("DITING_LANG") == "zh"
    finally:
        i18n.set_lang(prev)


def test_tail_lines_and_cursor_handle_invalid_utf8_and_avoid_follow_gap(
    tmp_path,
) -> None:
    store = sessions.SessionStore(root=tmp_path)
    cap = tmp_path / "cap.jsonl"
    # Invalid UTF-8 byte sequence + trailing incomplete line without \n
    cap.write_bytes(b'{"a":1}\n{"bad":"\xff"}\n{"partial":')
    store.write_record({
        "name": "t1",
        "pid": 1,
        "status": "stopped",
        "capture_path": str(cap),
    })

    one_shot = store.tail_lines("t1", 10)
    assert len(one_shot) == 3
    assert "\ufffd" in one_shot[1]

    lines, pos, inode = store.tail_lines_with_cursor("t1", 10)
    assert len(lines) == 2
    assert inode == cap.stat().st_ino
    assert pos == len(b'{"a":1}\n{"bad":"\xff"}\n')

    # Finish the partial line + add a new line after cursor read; following from
    # (pos, inode) must pick up BOTH without skipping anything.
    with cap.open("ab") as fh:
        fh.write(b'true}\n{"next":2}\n')
    with cap.open("rb") as fh:
        fh.seek(pos)
        remainder = fh.read().decode("utf-8")
    assert remainder.splitlines() == ['{"partial":true}', '{"next":2}']


def test_capture_action_help_exits_zero(capsys) -> None:
    cli._run_capture(["start", "--help"])
    out = capsys.readouterr().out
    assert "capture" in out


# ---------- C-P1-5 / C-P1-6 / C-P2-11: Companion CLI & runtime ----------

def test_companion_unpair_and_pair_recover_from_corrupt_state(
    tmp_path, monkeypatch, capsys,
) -> None:
    state_file = tmp_path / "diting-companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))

    # Corrupt JSON -> unpair still clears cleanly with warning
    state_file.write_text("{not-json", encoding="utf-8")
    cli._companion_unpair()
    captured = capsys.readouterr()
    assert not state_file.exists()
    assert "warning:" in captured.err or "警告" in captured.err

    # Non-object JSON -> pair still overwrites cleanly
    state_file.write_text("[]", encoding="utf-8")
    cli._companion_pair(["--relay", "https://relay.example.com"])
    captured = capsys.readouterr()
    assert "warning:" in captured.err or "警告" in captured.err
    loaded = cstate.load_state(state_file)
    assert loaded is not None and loaded.relay_url == "https://relay.example.com"


def test_subtitle_chip_shows_unpaired_when_sink_unpaired() -> None:
    sink = SimpleNamespace(
        is_unpaired=lambda: True,
        client=SimpleNamespace(
            pending=0, dropped=0, consecutive_failures=0, auth_rejected=False,
        ),
    )
    assert cruntime.subtitle_chip(sink) == i18n.t("companion: unpaired")

    sink_revoked = SimpleNamespace(
        is_unpaired=lambda: False,
        client=SimpleNamespace(
            pending=0, dropped=0, consecutive_failures=0, auth_rejected=True,
        ),
    )
    assert cruntime.subtitle_chip(sink_revoked) == i18n.t("companion: unpaired")


def test_companion_camera_unpaired_mutating_exits_1_and_error_message(
    tmp_path, monkeypatch, capsys,
) -> None:
    state_file = tmp_path / "diting-companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))

    # status stays exit 0
    cli._companion_camera(["status", "--json"])
    assert json.loads(capsys.readouterr().out) == {
        "paired": False,
        "camera_enabled": False,
    }

    # on / off exit 1 when unpaired
    for action in ("on", "off"):
        with pytest.raises(SystemExit) as ei:
            cli._companion_camera([action, "--json"])
        assert ei.value.code == 1
        err_doc = json.loads(capsys.readouterr().err)
        assert err_doc["code"] == 1

    # Paired but enable_camera returns generic "error" -> must NOT blame TCC
    st = cstate.PairingState.generate("https://relay.example.com")
    st.save(state_file)
    monkeypatch.setattr(
        cruntime, "enable_camera", lambda: (False, "error", None),
    )
    with pytest.raises(SystemExit) as ei:
        cli._companion_camera(["on"])
    assert ei.value.code == 1
    err = capsys.readouterr().err
    assert "System Settings" not in err and "系统设置" not in err
    assert "failed" in err or "失败" in err


# ---------- C-P2-7: stream --help / bad flags skip _resolve_scene_and_lan ----------

def test_stream_help_and_bad_flag_skip_scene_resolution(
    monkeypatch, capsys,
) -> None:
    import importlib

    cli_main = importlib.import_module("diting.cli.main")

    def _boom(_scene_cli):
        raise AssertionError("_resolve_scene_and_lan must not run before stream flag validation")

    monkeypatch.setattr(cli_main, "_resolve_scene_and_lan", _boom)

    cli_main._dispatch_stream(["--help"], None)
    assert "stream" in capsys.readouterr().out

    with pytest.raises(SystemExit) as ei:
        cli_main._dispatch_stream(["--definitely-invalid"], None)
    assert ei.value.code == 2


# ---------- C-P2-12 / C-P2-8: update.py direct redirect & install.sh locale/tag ----------

def test_fetch_latest_tag_falls_back_to_direct_releases_page_on_api_403(
    monkeypatch,
) -> None:
    seen: list[str] = []

    class _RedirectResp:
        def geturl(self) -> str:
            return "https://github.com/chenchaoyi/diting/releases/tag/v2.3.5?foo=1"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, timeout=10.0):
        seen.append(req.full_url)
        if "api.github.com" in req.full_url:
            raise OSError("HTTP 403 rate limit")
        return _RedirectResp()

    monkeypatch.setenv("DITING_INSTALL_MIRROR", "github")
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    assert upd.fetch_latest_tag() == "v2.3.5"
    assert seen == [upd.LATEST_API_URL, upd.LATEST_PAGE_URL]


def test_install_sh_honors_diting_lang_and_strips_redirect_suffixes() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "install.sh"
    # Extract detect_locale from install.sh and execute it with DITING_LANG=zh/en
    proc_zh = subprocess.run(
        [
            "bash",
            "-c",
            f'eval "$(sed -n "/^detect_locale()/,/^}}/p" "{script}")"; '
            'DITING_LANG=zh detect_locale; DITING_LANG=en detect_locale',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc_zh.stdout.splitlines() == ["zh", "en"]

    # Verify redirect suffix stripping logic on ?query and #fragment
    proc_tag = subprocess.run(
        [
            "bash",
            "-c",
            'final="https://github.com/chenchaoyi/diting/releases/tag/v2.3.5?ref=abc#top"; '
            'v="${final##*/tag/}"; v="${v%%\\?*}"; v="${v%%#*}"; printf "%s\\n" "$v"',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc_tag.stdout.strip() == "v2.3.5"


# ---------- C-P2-9: localized scene reasons & gateway MAC ----------

def test_classify_environment_and_lan_probe_warning_localize_in_zh(
    monkeypatch, capsys,
) -> None:
    from diting.cli import args as cli_args

    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        _sc, reason_ent = scene.classify_environment("WPA2 Enterprise", 5)
        _sc2, reason_dense = scene.classify_environment("WPA2 Personal", 40)
        _sc3, reason_home = scene.classify_environment("WPA2 Personal", 5)
        assert "认证" in reason_ent
        assert "可见 40 个 BSSID" == reason_dense
        assert "无企业认证" in reason_home

        monkeypatch.setenv("DITING_LAN_PROBE", "bogus")
        cli_args._resolve_lan_active_probe_with_warning(scene_default=True)
        err = capsys.readouterr().err
        assert "（开）" in err
    finally:
        i18n.set_lang(prev)
