"""Shared pytest hardening for the diting test suite.

Self-test mute: never forward events to a real paired phone from a test
run. Many tests build a full ``DitingApp``, which wires the companion sink
from a ``diting-companion.json`` in the working tree (the developer's real
pairing) and would push synthetic test events to their phone — most
visibly the smoke / event tests. We force the companion self-test mute ON
for the whole session; companion tests that exercise forwarding opt out
per-test (``monkeypatch.delenv("DITING_COMPANION")`` + their own
``DITING_COMPANION_STATE`` / a directly-constructed ``CompanionSink``),
which restores cleanly afterwards.
"""
from __future__ import annotations

import os

import pytest


from diting import i18n


@pytest.fixture(autouse=True, scope="session")
def _mute_companion_in_tests(tmp_path_factory: pytest.TempPathFactory):
    os.environ["DITING_COMPANION"] = "0"
    # Isolate `~/.diting` (daemon.lock / daemon-status.json / capture sessions)
    # and `diting-outages.jsonl` so running `pytest` on a Mac with an active
    # 24x7 `diting daemon` never sees the host lockfile or pollutes host logs.
    isolated_state = tmp_path_factory.mktemp("diting-test-state")
    os.environ["DITING_STATE_DIR"] = str(isolated_state)
    os.environ["DITING_OUTAGE_LOG"] = str(isolated_state / "test-outages.jsonl")
    os.environ["DITING_FAMILIARITY_STORE"] = str(isolated_state / "test-familiarity.json")
    yield


@pytest.fixture(autouse=True)
def _restore_i18n_lang():
    """Keep process-global ``i18n._lang`` isolated per test.

    CLI tests that invoke ``cli.main`` under ``DITING_LANG=zh`` mutate the
    module-level language singleton; restoring it after each test prevents
    order-dependent cross-test leakage under ``pytest-xdist``.
    """
    saved = i18n.get_lang()
    try:
        yield
    finally:
        i18n.set_lang(saved)
