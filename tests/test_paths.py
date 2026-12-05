"""Tests for `diting.paths` — config dir resolution, CWD fallback, and
private (`0600`/`0700`) atomic file persistence."""

from __future__ import annotations

import stat
from datetime import datetime, timezone
from pathlib import Path

from diting import familiarity, network, scenes_config
from diting.companion import state as companion_state
from diting.event_log import EventLogger
from diting.paths import atomic_write_text, config_dir, resolve_user_file
from diting.sessions import SessionStore


def test_config_dir_precedence(monkeypatch, tmp_path):
    xdg = tmp_path / "xdg"
    explicit = tmp_path / "explicit"

    monkeypatch.delenv("DITING_CONFIG_DIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert config_dir() == Path.home() / ".config" / "diting"

    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    assert config_dir() == xdg / "diting"

    monkeypatch.setenv("DITING_CONFIG_DIR", str(explicit))
    assert config_dir() == explicit


def test_resolve_user_file_prefers_config_dir_with_cwd_fallback(
    monkeypatch, tmp_path,
):
    cfg = tmp_path / "cfg"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.setenv("DITING_CONFIG_DIR", str(cfg))
    monkeypatch.chdir(cwd)
    for var in (
        "DITING_INVENTORY",
        "DITING_SCENES_FILE",
        "DITING_FAMILIARITY_STORE",
        "DITING_COMPANION_STATE",
    ):
        monkeypatch.delenv(var, raising=False)

    # 1. Fresh environment: defaults to ~/.config/diting/<file> (never CWD).
    assert network.resolve_config_path() == cfg / "aps.yaml"
    assert scenes_config.resolve_scenes_path() == cfg / "scenes.yaml"
    assert familiarity.default_store_path() == cfg / "diting-familiarity.json"
    assert companion_state.default_state_path() == cfg / "diting-companion.json"

    # 2. Legacy CWD file exists (config-dir file absent): falls back to CWD.
    legacy = cwd / "aps.yaml"
    legacy.write_text("aps: []\n", encoding="utf-8")
    assert network.resolve_config_path() == Path("aps.yaml")

    # 3. Both exist: config-dir file wins.
    cfg.mkdir(parents=True)
    preferred = cfg / "aps.yaml"
    preferred.write_text("aps: []\n", encoding="utf-8")
    assert network.resolve_config_path() == preferred

    # 4. Env var always wins over both.
    override = tmp_path / "override.yaml"
    monkeypatch.setenv("DITING_INVENTORY", str(override))
    assert resolve_user_file("aps.yaml", env_var="DITING_INVENTORY") == override


def test_sensitive_files_enforce_private_permissions(tmp_path):
    # Atomic write creates 0700 parent (new dir) and 0600 file, no leftover .tmp.
    managed_dir = tmp_path / "diting"
    target = managed_dir / "secret.json"
    atomic_write_text(target, '{"ok": true}\n', mode=0o600)
    assert stat.S_IMODE(managed_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert list(managed_dir.glob("*.tmp")) == []

    # JSONL EventLogger creates 0600 file.
    log_path = tmp_path / "capture.jsonl"
    logger = EventLogger.to_path(str(log_path))
    logger.emit_session_meta(scene="home", scene_source="default")
    logger.close()
    assert stat.S_IMODE(log_path.stat().st_mode) == 0o600

    # FamiliarityStore flush creates 0600 file.
    fam_path = tmp_path / "diting" / "diting-familiarity.json"
    store = familiarity.FamiliarityStore(fam_path)
    store.observe_seen("ap:aa:bb:cc:dd:ee:ff", "ap", datetime.now(timezone.utc))
    store.flush()
    assert stat.S_IMODE(fam_path.stat().st_mode) == 0o600

    # SessionStore creates 0700 dirs and 0600 session record.
    sess_root = tmp_path / ".diting"
    ss = SessionStore(sess_root)
    ss.write_record({"name": "demo", "pid": 1, "status": "stopped"})
    assert stat.S_IMODE(sess_root.stat().st_mode) == 0o700
    assert stat.S_IMODE(ss.sessions_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(ss.captures_dir.stat().st_mode) == 0o700
    rec_path = ss.sessions_dir / "demo.json"
    assert stat.S_IMODE(rec_path.stat().st_mode) == 0o600
