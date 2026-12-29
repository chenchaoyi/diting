"""Regression tests for Wave 4 UX resilience, responsive TUI & CLI polish."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from diting import i18n
from diting.analysis.models import NetworkAggregate
from diting.analysis.render import _render_per_network
from diting.camera_checkup import run_room_checkup
from diting.cli import checkup_cmd, sensors_cmd, troubleshoot_cmd
from diting.companion import state as cstate
from diting.companion.camera import CameraSessionDriver
from diting.gateway_audit import GatewayAuditReport
from diting.models import Connection
from diting.tui.detail_modals import LANProbeConsentScreen
from diting.tui.info_modals import CompanionScreen


def test_checkup_reports_unavailable_when_all_sensors_fail(capsys):
    async def _fail_gw(_ip):
        return GatewayAuditReport(gateway_ip=None, verdict="unavailable")

    # Simulate zero data from every sensor plus a recorded error.
    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=False,
            include_ble=True,
            include_gateway=True,
            lan_hosts=[],
            wifi_aps=[],
            onvif_devices=[],
            ble_devices=[],
            gateway_auditor=_fail_gw,
        )
    )
    # Without errors, empty results remain clear (empty room).
    assert report.verdict == "clear"

    # With an error (e.g. gateway audit raises while all other sensors empty), verdict is unavailable.
    async def _boom_gw(_ip):
        raise RuntimeError("boom")

    err_report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=False,
            include_ble=True,
            include_gateway=True,
            lan_hosts=[],
            wifi_aps=[],
            onvif_devices=[],
            ble_devices=[],
            gateway_auditor=_boom_gw,
        )
    )
    assert err_report.verdict == "unavailable"
    checkup_cmd._print_report_human(err_report)
    out = capsys.readouterr().out
    assert "No networked cameras" not in out


def test_checkup_rejects_flag_as_duration_value(capsys):
    with pytest.raises(SystemExit) as exc:
        checkup_cmd._run_checkup(["--duration", "--json"])
    assert exc.value.code == 2
    assert "error" in capsys.readouterr().err


def test_parse_sensors_rejects_empty_commas():
    with pytest.raises(ValueError):
        sensors_cmd._parse_sensors(",,,", raise_on_error=True)


def test_troubleshoot_en_human_labels_and_snr_thresholds():
    prev_lang = i18n.get_lang()
    try:
        i18n.set_lang(i18n.EN)
        conn = Connection(
            ssid="TestNet", bssid="aa:bb:cc:dd:ee:ff", rssi_dbm=-72,
            noise_dbm=-92, tx_rate_mbps=300.0, channel=36,
            channel_width_mhz=80, channel_band="5 GHz",
            phy_mode="802.11ax", security="WPA2",
            mcs_index=9, nss=2,
            timestamp=datetime.now(timezone.utc),
        )
        res = troubleshoot_cmd.diagnose_from_connection("zoom", conn)
        # SNR = 20 dB → warn band should emit a recommendation now.
        assert any("18–24 dB" in r for r in res["recommendations"])
        human = troubleshoot_cmd._render_human({
            "scenario": "zoom",
            "source": "log",
            "verdict": "warn",
            "checks": [
                {"name": "packet_loss", "status": "warn", "summary": "2 loss bursts"},
                {"name": "co_channel_crowding", "status": "ok", "summary": "1 co-channel APs"},
            ],
            "recommendations": [],
        })
        assert "Packet loss:" in human
        assert "Co-channel crowding:" in human
        assert "packet_loss" not in human
    finally:
        i18n.set_lang(prev_lang)


def test_analysis_render_per_network_aligns_cjk_labels():
    nets = (
        NetworkAggregate(
            network_label="客厅-WiFi", ssid="客厅-WiFi", bssid=None,
            total=12, counts_by_type={"roam": 12},
        ),
        NetworkAggregate(
            network_label="OfficeNet", ssid="OfficeNet", bssid=None,
            total=5, counts_by_type={"roam": 5},
        ),
    )
    lines = _render_per_network(nets)
    row_cjk = next(l for l in lines if "客厅-WiFi" in l)
    row_ascii = next(l for l in lines if "OfficeNet" in l)
    # Column position (in terminal cells) of the total count must align identically.
    idx_cjk = i18n.cell_len(row_cjk.split("12")[0])
    idx_ascii = i18n.cell_len(row_ascii.split("5")[0])
    # 12 is 2 chars, 5 is 1 char right-aligned in width 6 -> difference is 1 cell.
    assert idx_ascii - idx_cjk == 1


def test_companion_screen_requires_confirm_and_honours_muted_mode(monkeypatch, tmp_path: Path):
    state_path = tmp_path / "companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_path))
    monkeypatch.setenv("DITING_COMPANION", "0")
    st = cstate.PairingState.generate("https://relay.example")
    st.save(state_path)

    screen = CompanionScreen()
    assert "muted" in screen._presence_text().plain or "静音" in screen._presence_text().plain

    # First press of unpair arms confirmation without deleting state!
    screen.action_unpair()
    assert state_path.exists()
    assert screen._active_pending_confirm() == "unpair"
    _body, footer = screen._content()
    assert "u" in footer.plain

    # Pressing r arms repair instead (cancelling unpair), still preserving state!
    screen.action_repair()
    assert state_path.exists()
    assert screen._active_pending_confirm() == "repair"


def test_lan_probe_consent_screen_binds_n_to_cancel():
    keys = {b.key for b in LANProbeConsentScreen.BINDINGS}
    assert {"escape", "q", "n", "y"} <= keys


def test_camera_session_driver_cleans_up_after_real_subprocess_eof_with_frames():
    """If a CamStream's underlying subprocess exits after yielding >=1 frame,
    CameraSessionDriver must flip active=False and emit a stopped audit."""
    audits: list[dict] = []

    class _FakeSink:
        def __init__(self):
            self.sent = []
            self._polled = False

        def drain_commands(self):
            if self._polled:
                return []
            self._polled = True
            from datetime import timedelta
            exp = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
            return [{"cmd": "camera.start", "cmd_id": "c1", "exp": exp}]

        def send_frame(self, frame):
            self.sent.append(frame)
            return 200

        def offer_audit(self, ev):
            audits.append(ev)

    class _ExitedProc:
        def poll(self):
            return 1  # exited unexpectedly

    class _ExitedSubprocessStream:
        def __init__(self):
            self._proc = _ExitedProc()
            self.closed = False

        def frames(self):
            yield {"fmt": "jpeg", "w": 16, "h": 12, "b64": "AA=="}

        def close(self):
            self.closed = True

    sink = _FakeSink()
    stream = _ExitedSubprocessStream()
    driver = CameraSessionDriver(
        sink=sink,
        open_stream=lambda **_kw: stream,
    )
    driver.tick()
    # Wait briefly for the pump thread to send 1 frame, hit subprocess EOF, and emit the audit.
    deadline = time.monotonic() + 2.0
    while (
        driver.active
        or not any(a.get("detail", {}).get("phase") == "stopped" for a in audits)
    ) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert driver.active is False
    assert stream.closed is True
    assert len(sink.sent) == 1
    assert any(a.get("detail", {}).get("phase") == "stopped" for a in audits)


def test_i18n_stirring_does_not_collide_with_jitter():
    prev = i18n.get_lang()
    try:
        i18n.set_lang(i18n.ZH)
        assert i18n.t("stirring") == "扰动"
        assert i18n.t("stirring") != i18n.t("Jitter")
    finally:
        i18n.set_lang(prev)


def test_wifi_join_worker_does_not_cancel_background_pollers():
    """P0 regression: _dispatch_wifi_join must isolate its exclusive worker group
    so joining a Wi-Fi network never cancels the live Wi-Fi / BLE pollers."""
    from diting.backend import AssociateResult, WiFiBackend
    from diting.network import NetworkInventory
    from diting.tui import DitingApp

    calls: list[str] = []

    class _JoinBackend(WiFiBackend):
        name = "fake-join"

        def get_connection(self):
            return None

        def scan(self):
            return []

        def permission_state(self):
            return "granted"

        def associate(self, ssid: str, *, bssid: str | None = None):
            calls.append(ssid)
            time.sleep(0.05)
            return AssociateResult(ok=True, ssid=ssid, bssid=bssid)

    async def _run():
        app = DitingApp(
            _JoinBackend(),
            NetworkInventory(),
            ble_helper_path="",
            enable_latency=False,
            enable_environment=False,
            enable_mdns=False,
            enable_lan=False,
        )
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.1)
            poller_workers = [w for w in app.workers if w.name == "poller"]
            assert poller_workers and not poller_workers[0].is_cancelled
            app._dispatch_wifi_join(ssid="CafeWiFi", bssid=None)
            # Second concurrent call while in-flight must be ignored.
            app._dispatch_wifi_join(ssid="CafeWiFi", bssid=None)
            await pilot.pause(0.15)
            assert not poller_workers[0].is_cancelled
            assert calls == ["CafeWiFi"]

    asyncio.run(_run())


def test_calibrate_duration_rejects_non_finite_and_control_char_cell_len():
    with pytest.raises(SystemExit) as exc:
        asyncio.run(sensors_cmd._run_calibrate(["--duration", "-inf"]))
    assert exc.value.code == 2
    assert i18n.cell_len("\x07") == 0
    assert troubleshoot_cmd._localize_check_name("telemetry") == "Telemetry"
    assert troubleshoot_cmd._localize_check_name("latency_jitter") == "Latency / jitter"
    assert troubleshoot_cmd._localize_check_name("inter_ap_roams") == "Inter-AP roams"
    assert troubleshoot_cmd._localize_check_name("roam_rate") == "Roam rate"

