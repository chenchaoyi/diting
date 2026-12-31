"""Round 7 convergence regression tests: real DitingApp._apply_companion_sink,
WiFiAssociate outer exit-code parity, LANInventoryPoller probe_ssdp(listen_s=),
gateway_audit.is_lan_http_url port bounds, and CLI registry metadata."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace

from diting import _helper, gateway_audit, lan, lan_probes
from diting.cli import registry
from diting.tui import app as tui_app


def test_diting_app_apply_companion_sink_exists_and_detaches_on_revocation():
    assert callable(getattr(tui_app.DitingApp, "_apply_companion_sink", None))

    closed = {"sink": 0, "flush_timer": 0, "cam_timer": 0, "observer": "unset"}
    workers: list[object] = []

    fake_sink = SimpleNamespace(
        is_unpaired=lambda: False,
        refresh_camera_enabled=lambda: True,
        client=SimpleNamespace(pending=0, auth_rejected=True),
        close=lambda: closed.__setitem__("sink", closed["sink"] + 1),
    )
    fake_flush_timer = SimpleNamespace(
        stop=lambda: closed.__setitem__("flush_timer", closed["flush_timer"] + 1),
    )
    fake_cam_timer = SimpleNamespace(
        stop=lambda: closed.__setitem__("cam_timer", closed["cam_timer"] + 1),
    )
    fake_logger = SimpleNamespace(
        set_observer=lambda obs: closed.__setitem__("observer", obs),
    )

    class _StubApp:
        _apply_companion_sink = tui_app.DitingApp._apply_companion_sink
        _is_companion_revoked = tui_app.DitingApp._is_companion_revoked
        _companion_flush = tui_app.DitingApp._companion_flush

        def __init__(self):
            self._companion_sink = fake_sink
            self._companion_flush_inflight = False
            self._camera_tick_inflight = False
            self._companion_flush_timer = fake_flush_timer
            self._camera_timer = fake_cam_timer
            self._camera_driver = None
            self._familiarity_store = None
            self._event_logger = fake_logger
            self.is_mounted = True
            self.sub_title = "initial"

        def _build_subtitle(self):
            return "detached"

        def run_worker(self, coro, **_kw):
            workers.append(coro)

    stub = _StubApp()
    asyncio.run(stub._companion_flush())

    assert stub._companion_sink is None
    assert stub._companion_flush_timer is None
    assert stub._camera_timer is None
    assert closed["sink"] == 1
    assert closed["flush_timer"] == 1
    assert closed["cam_timer"] == 1
    assert closed["observer"] is None
    assert stub.sub_title == "detached"


def test_wifi_associate_swift_outer_exit_codes_match_python_contract(monkeypatch):
    """`_helper._ASSOCIATE_EXIT_TO_CODE` maps exit codes 5/6/7/8 deterministically
    when inner JSON is unreadable, matching `associateExitCode(forJSONCode:)`
    verified in compiled `HelperCoreTests.swift`."""
    assert _helper._ASSOCIATE_EXIT_TO_CODE == {
        5: "enterprise_unsupported",
        6: "cancelled",
        7: "auth_failed",
        8: "ssid_not_found",
    }
    for exit_code, expected_code in _helper._ASSOCIATE_EXIT_TO_CODE.items():
        class _Proc:
            returncode = exit_code
            stdout = b""
            stderr = b"launch failed"

        monkeypatch.setattr(_helper.subprocess, "run", lambda *a, **kw: _Proc())
        res = _helper.associate("/fake/diting-app", "TestSSID")
        assert res.ok is False
        assert res.error_code == expected_code


def test_lan_poller_calls_probe_ssdp_with_valid_listen_s_kwarg(monkeypatch):
    # Verify real probe_ssdp signature accepts listen_s and rejects timeout_s.
    sig = inspect.signature(lan_probes.probe_ssdp)
    assert "listen_s" in sig.parameters
    assert "timeout_s" not in sig.parameters

    seen_calls: list[dict] = []

    async def spy_probe_ssdp(*, listen_s: float = 3.0, mx: int = 2):
        seen_calls.append({"listen_s": listen_s, "mx": mx})
        return {}

    async def fake_probe_nbns(_ips):
        return {}

    monkeypatch.setattr(lan_probes, "probe_ssdp", spy_probe_ssdp)
    monkeypatch.setattr(lan_probes, "probe_nbns", fake_probe_nbns)

    poller = lan.LANInventoryPoller(
        connection_provider=lambda: None,
        ssdp_timeout_s=1.5,
        upnp_fetch_enabled=False,
    )
    asyncio.run(poller._run_active_probes(conn=SimpleNamespace(ssid="X"), ssdp_task=None))
    assert seen_calls == [{"listen_s": 1.5, "mx": 2}]


def test_gateway_audit_is_lan_http_url_rejects_out_of_range_and_malformed_ports():
    assert gateway_audit.is_lan_http_url("http://192.168.1.1:5000/rootDesc.xml") is True
    assert gateway_audit.is_lan_http_url("http://192.168.1.1/rootDesc.xml") is True
    assert gateway_audit.is_lan_http_url("http://192.168.1.1:99999/desc.xml") is False
    assert gateway_audit.is_lan_http_url("http://192.168.1.1:0/desc.xml") is False
    assert gateway_audit.is_lan_http_url("http://192.168.1.1:abc/desc.xml") is False


def test_cli_registry_companion_json_and_calibrate_cancel_exit_code():
    by_name = {c["name"]: c for c in registry._COMMANDS}
    companion_flags = {f["name"] for f in by_name["companion"]["flags"]}
    assert "--json" in companion_flags
    assert "camera" in by_name["companion"]["summary"]
    assert by_name["calibrate"]["exit_codes"].get("130")
