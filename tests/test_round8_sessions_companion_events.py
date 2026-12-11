"""Round 8 regression tests: SessionStore path-traversal prevention,
CompanionScreen relay validation before save, `companion camera --json`,
EventLogger `~` expansion, and event_to_jsonl full Event union coverage."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import _helper, cli, event_log, events
from diting.cli import args as cli_args
from diting.companion import state as cstate
from diting.sessions import SessionError, SessionStore
from diting.tui.app import CompanionScreen


def test_session_store_rejects_path_traversal_on_read_write_delete(tmp_path: Path):
    outside = tmp_path / "secret.json"
    outside.write_text(json.dumps({"name": "secret", "status": "running", "pid": 999999}))
    store = SessionStore(root=tmp_path / "root")

    for bad in ("..", ".", "../secret", "../../etc/passwd", str(outside.with_suffix(""))):
        with pytest.raises(SessionError):
            store.validate_name(bad)
        assert store.read_record(bad) is None
        assert store.delete_record(bad) is False
        with pytest.raises(SessionError):
            store.write_record({"name": bad})

    # External file must remain completely untouched.
    assert outside.exists()


def test_companion_screen_does_not_persist_invalid_relay_or_crash_compose(
    monkeypatch, tmp_path: Path,
):
    state_path = tmp_path / "companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_path))
    monkeypatch.setenv("DITING_COMPANION_RELAY", "ftp://invalid-relay")

    screen = CompanionScreen()
    body, footer = screen._content()
    assert "http" in body.plain.lower() or "relay" in body.plain.lower()
    assert not state_path.exists()
    assert footer.plain


def test_companion_camera_cli_supports_json_mode(monkeypatch, tmp_path: Path, capsys):
    state_path = tmp_path / "companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_path))

    # Unpaired --json
    cli._companion_camera(["--json"])
    out = json.loads(capsys.readouterr().out)
    assert out == {"paired": False, "camera_enabled": False}

    # Paired status --json
    st = cstate.PairingState.generate("https://relay.example")
    st.save(state_path)
    cli._companion_camera(["status", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out == {"paired": True, "camera_enabled": False}

    # Enable on --json
    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/bin")
    monkeypatch.setattr(
        _helper,
        "camsnap",
        lambda _b, **_kw: ({"fmt": "jpeg", "w": 640, "h": 480, "b64": "AA=="}, "ok"),
    )
    cli._companion_camera(["on", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["camera_enabled"] is True
    assert out["width"] == 640

    # Disable off --json
    cli._companion_camera(["off", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out == {"paired": True, "camera_enabled": False}


def test_event_logger_and_resolve_log_path_expand_tilde(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cli_args._resolve_log_path("~/demo.jsonl") == str(tmp_path / "demo.jsonl")

    logger = event_log.EventLogger.to_path("~/nested-demo.jsonl")
    try:
        assert logger._path == tmp_path / "nested-demo.jsonl"
        assert (tmp_path / "nested-demo.jsonl").exists()
    finally:
        logger.close()


def test_event_to_jsonl_handles_network_change_insight_and_lan_consent():
    ts = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)

    nc = json.loads(
        events.event_to_jsonl(
            events.NetworkChangeEvent(
                timestamp=ts,
                previous_router_ip="192.168.1.1",
                new_router_ip="10.0.0.1",
                previous_ssid="Home",
                new_ssid="Office",
            )
        )
    )
    assert nc["type"] == "network_change"
    assert nc["new_router_ip"] == "10.0.0.1"

    ins = json.loads(
        events.event_to_jsonl(
            events.InsightEvent(
                timestamp=ts,
                code="loss_observed",
                severity="warn",
                detail={"peak_pct": 25.0},
            )
        )
    )
    assert ins["type"] == "insight"
    assert ins["code"] == "loss_observed"
    assert ins["detail"] == {"peak_pct": 25.0}

    consent = json.loads(
        events.event_to_jsonl(
            events.LANActiveProbeConsentedEvent(
                timestamp=ts,
                scene="public",
                ssid="CafeWiFi",
                nbns_packets=3,
                ssdp_packets=1,
                mdns_packets=1,
            )
        )
    )
    assert consent["type"] == "lan_active_probe_consented"
    assert consent["nbns_packets"] == 3
    assert SimpleNamespace(**consent).scene == "public"
