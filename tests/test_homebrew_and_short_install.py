"""Tests for Homebrew Tap Cask rendering (`scripts/render_homebrew_cask.py`),
Homebrew-aware `diting update` delegation, and `ccy.dev`/`ccy.pub` short
installer URL fallbacks."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from diting import cli, i18n
from diting import update as upd

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_cask_renderer():
    spec = importlib.util.spec_from_file_location(
        "render_homebrew_cask",
        REPO_ROOT / "scripts/render_homebrew_cask.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_render_homebrew_cask_from_shasums_and_ruby_syntax(tmp_path: Path) -> None:
    mod = _load_cask_renderer()
    arm_sha = "69035f637e6c90408505bf759ec410b926855241201e260a82931f1d9e7174f7"
    intel_sha = "cf276676d8a43e6c9dedcc91e7339d1be0cc6c81cc36a6da8cb96dbe6f22cc1d"
    shasums = tmp_path / "SHASUMS256.txt"
    shasums.write_text(
        f"{arm_sha}  diting-3.0.0-darwin-arm64.tar.gz\n"
        f"{intel_sha}  diting-3.0.0-darwin-x86_64.tar.gz\n",
        encoding="utf-8",
    )
    out_rb = tmp_path / "Casks/diting.rb"
    rc = mod.main([
        "--version", "v3.0.0",
        "--shasums-file", str(shasums),
        "--output", str(out_rb),
    ])
    assert rc == 0
    text = out_rb.read_text(encoding="utf-8")
    assert 'cask "diting" do' in text
    assert 'version "3.0.0"' in text
    assert arm_sha in text and intel_sha in text
    assert 'depends_on macos: :ventura' in text
    assert 'app "diting-#{version}/share/diting.app"' in text
    assert 'binary "diting-#{version}/libexec/diting/diting", target: "diting"' in text
    assert 'postflight_steps do' in text
    assert '"dev.ccy.diting.daemon"' in text
    assert '"dev.ccy.diting.menubar"' in text
    assert 'quit:      "dev.ccy.diting.desktop"' in text

    ruby = shutil.which("ruby")
    if ruby:
        proc = subprocess.run([ruby, "-c", str(out_rb)], capture_output=True, text=True, timeout=5)
        assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    ("version", "shasums_body"),
    [
        ("not-a-semver", "a" * 64 + "  diting-3.0.0-darwin-arm64.tar.gz\n" + "b" * 64 + "  diting-3.0.0-darwin-x86_64.tar.gz\n"),
        ("3.0.0", "a" * 64 + "  diting-3.0.0-darwin-arm64.tar.gz\n"),  # missing x86_64
        ("3.0.0", "not64hex  diting-3.0.0-darwin-arm64.tar.gz\n" + "b" * 64 + "  diting-3.0.0-darwin-x86_64.tar.gz\n"),
    ],
)
def test_render_homebrew_cask_fails_closed_on_bad_input(
    tmp_path: Path,
    version: str,
    shasums_body: str,
) -> None:
    mod = _load_cask_renderer()
    shasums = tmp_path / "SHASUMS256.txt"
    shasums.write_text(shasums_body, encoding="utf-8")
    out_rb = tmp_path / "diting.rb"
    rc = mod.main([
        "--version", version,
        "--shasums-file", str(shasums),
        "--output", str(out_rb),
    ])
    assert rc == 1
    assert not out_rb.exists()


def test_release_workflow_wires_homebrew_tap_automation() -> None:
    wf = (REPO_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "HOMEBREW_TAP_TOKEN" in wf
    assert "scripts/render_homebrew_cask.py" in wf
    assert "chenchaoyi/homebrew-tap.git" in wf


def test_is_homebrew_install_detects_symlinked_caskroom_binary(tmp_path: Path) -> None:
    cask_bin = tmp_path / "opt/homebrew/Caskroom/diting/3.0.0/diting-3.0.0/libexec/diting/diting"
    cask_bin.parent.mkdir(parents=True)
    cask_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    symlink_bin = tmp_path / "opt/homebrew/bin/diting"
    symlink_bin.parent.mkdir(parents=True)
    symlink_bin.symlink_to(cask_bin)

    assert upd.is_homebrew_install(symlink_bin) is True
    assert upd.is_homebrew_install(tmp_path / ".local/bin/diting") is False


def test_cli_update_delegates_to_homebrew_when_cask_installed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("diting.__version__", "3.0.0", raising=False)
    monkeypatch.setattr(upd, "fetch_latest_tag", lambda **_k: "v3.1.0")
    monkeypatch.setattr(upd, "is_homebrew_install", lambda *_a, **_k: True)
    monkeypatch.setattr(
        upd,
        "run_installer",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not run install.sh under Homebrew")),
    )

    # 1. --json keeps exact backwards-compatible object shape.
    with pytest.raises(SystemExit) as exc_json:
        cli._run_update(["--json"])
    assert exc_json.value.code == 0
    assert json.loads(capsys.readouterr().out) == {
        "current": "3.0.0",
        "latest": "3.1.0",
        "update_available": True,
    }

    # 2. --check points to `brew upgrade --cask diting` (EN & ZH).
    with pytest.raises(SystemExit) as exc_chk:
        cli._run_update(["--check"])
    assert exc_chk.value.code == 0
    assert "brew upgrade --cask diting" in capsys.readouterr().out

    prev_lang = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        with pytest.raises(SystemExit):
            cli._run_update(["--check"])
        zh_chk = capsys.readouterr().out
        assert "运行 `brew upgrade --cask diting` 进行升级。" in zh_chk
    finally:
        i18n.set_lang(prev_lang)

    # 3. Live `diting update` calls `run_homebrew_upgrade()`.
    called = {"brew": 0}

    def _fake_brew_upgrade() -> int:
        called["brew"] += 1
        return 0

    monkeypatch.setattr(upd, "run_homebrew_upgrade", _fake_brew_upgrade)
    with pytest.raises(SystemExit) as exc_up:
        cli._run_update([])
    assert exc_up.value.code == 0
    assert called["brew"] == 1
    capsys.readouterr()


def test_run_installer_falls_back_to_ccy_dev_short_url(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_urls: list[str] = []

    class _Resp:
        def __init__(self, body: bytes):
            self._body = body

        def __enter__(self):
            return io.BytesIO(self._body)

        def __exit__(self, *_a):
            return False

    def _fake_urlopen(req, timeout=30.0):
        url = req.full_url
        seen_urls.append(url)
        if url == "https://ccy.dev/diting/install":
            return _Resp(b"#!/usr/bin/env bash\necho ok\n")
        raise OSError("github + public proxies blocked")

    monkeypatch.setenv("DITING_INSTALL_MIRROR", "auto")
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    class _Proc:
        returncode = 0

    monkeypatch.setattr("subprocess.run", lambda *_a, **_k: _Proc())
    rc = upd.run_installer("v3.0.0")
    assert rc == 0
    assert seen_urls[-1] == "https://ccy.dev/diting/install"


def test_installer_menubar_relaunch_uses_open_dash_n_and_daemon_cold_boot_wait() -> None:
    """Regression guard: `install.sh` must pass `-n` to `/usr/bin/open -g` so
    concurrent short-lived `diting.app --args scan/connection` LaunchServices
    helper calls cannot swallow the Menu Bar relaunch, and `start_daemon` must
    wait >= 10s for first-run macOS XProtect scans on newly signed binaries."""
    import inspect
    from diting import daemon

    install_sh = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
    assert '/usr/bin/open -g -n "${DST_BUNDLE}"' in install_sh
    assert '/usr/bin/open -g "${DST_BUNDLE}"' not in install_sh

    sig = inspect.signature(daemon.start_daemon)
    assert float(sig.parameters["wait_s"].default) >= 10.0


def test_github_workflows_do_not_reference_retired_runner_images() -> None:
    """Class-wide CI workflow guard: GitHub Actions retired `macos-14` (`macos-14-arm64-us-default`)
    and older macOS/Ubuntu images; forbid retired `runs-on:` labels across all `.github/workflows/*.yml`."""
    import re

    retired_labels = {
        "macos-11",
        "macos-12",
        "macos-13",
        "macos-14",
        "macos-14-large",
        "macos-14-xlarge",
        "ubuntu-18.04",
        "ubuntu-20.04",
    }
    runs_on_re = re.compile(r"^\s*runs-on:\s*([A-Za-z0-9_.-]+)\s*$", re.MULTILINE)
    workflows = sorted((REPO_ROOT / ".github/workflows").glob("*.yml"))
    assert workflows, "expected at least one workflow under .github/workflows"
    offenders: list[str] = []
    for wf in workflows:
        text = wf.read_text(encoding="utf-8")
        for match in runs_on_re.finditer(text):
            label = match.group(1).strip()
            if label in retired_labels:
                offenders.append(f"{wf.name}:{label}")
    assert not offenders, f"retired GitHub Actions runner image(s) referenced: {offenders}"


