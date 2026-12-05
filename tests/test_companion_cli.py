"""`diting companion` subcommand tests (pair / status / unpair)."""

from __future__ import annotations

import pytest

from diting import cli, companion


def test_pair_status_unpair_round_trip(tmp_path, monkeypatch, capsys):
    from diting import i18n
    from diting.companion import runtime as cruntime

    monkeypatch.setattr(i18n, "_lang", i18n.EN)
    monkeypatch.setattr(cruntime, "delete_remote_channel", lambda st: True)
    state = tmp_path / "companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state))

    cli._run_companion(["pair", "--relay", "https://relay.example"])
    out = capsys.readouterr().out
    assert "Companion pairing" in out
    assert "https://relay.example" in out
    assert state.exists()

    cli._run_companion(["status"])
    out = capsys.readouterr().out
    assert "Paired" in out and "https://relay.example" in out

    cli._run_companion(["unpair"])
    assert "Unpaired" in capsys.readouterr().out
    assert not state.exists()

    cli._run_companion(["status"])  # default action is status
    assert "Not paired" in capsys.readouterr().out


def test_unpair_and_repair_call_delete_channel(tmp_path, monkeypatch):
    from diting.companion import runtime as cruntime
    from diting.companion import state as cstate

    deleted: list[str] = []
    monkeypatch.setattr(
        cruntime,
        "delete_remote_channel",
        lambda st: deleted.append(st.channel) or True,
    )
    state_path = tmp_path / "companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_path))

    cli._run_companion(["pair", "--relay", "https://relay.example"])
    first_ch = cstate.load_state(state_path).channel
    assert deleted == []

    # Re-pairing deletes the superseded channel on the relay.
    cli._run_companion(["pair", "--relay", "https://relay.example"])
    second_ch = cstate.load_state(state_path).channel
    assert deleted == [first_ch]
    assert second_ch != first_ch

    # Unpairing deletes the active channel on the relay.
    cli._run_companion(["unpair"])
    assert deleted == [first_ch, second_ch]


def test_unknown_action_exits_2(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_COMPANION_STATE", str(tmp_path / "c.json"))
    with pytest.raises(SystemExit) as exc:
        cli._run_companion(["bogus"])
    assert exc.value.code == 2


def test_relay_url_precedence(monkeypatch):
    monkeypatch.delenv("DITING_COMPANION_RELAY", raising=False)
    assert cli._companion_relay_url(["--relay", "https://x"]) == "https://x"
    assert cli._companion_relay_url(["--relay=https://y"]) == "https://y"
    monkeypatch.setenv("DITING_COMPANION_RELAY", "https://env")
    assert cli._companion_relay_url([]) == "https://env"
    monkeypatch.delenv("DITING_COMPANION_RELAY")
    assert cli._companion_relay_url([]) == companion.DEFAULT_RELAY_URL
