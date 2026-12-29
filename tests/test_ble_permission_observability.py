"""Tests for BLE permission observability in checkup, scan, session_meta, and analyze."""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from diting import _helper, camera_checkup, i18n, permission
from diting.analysis.aggregators import analyze
from diting.analysis.render import render, render_markdown
from diting.backend import WiFiBackend
from diting.capture import CaptureEngine
from diting.cli import checkup_cmd, sensors_cmd
from diting.event_log import EventLogger
from diting.models import Connection
from diting.network import NetworkInventory


class _FakeBLEPoller:
    """Stub BLEPoller yielding zero or custom updates with a configurable permission_state."""

    def __init__(
        self,
        binary: str,
        *,
        presence_gate_s: float = 0.0,
        permission_state: str = "unknown",
        yield_update: bool = False,
    ) -> None:
        self.binary = binary
        self.permission_state = permission_state
        self._yield_update = yield_update
        self.stopped = False

    async def events(self):
        if self._yield_update:
            yield SimpleNamespace(
                devices=(),
                connected=(),
                permission_state=self.permission_state,
                timestamp=datetime.now(timezone.utc),
            )
            return
        await asyncio.sleep(0.05)
        return

    def stop(self) -> None:
        self.stopped = True


@pytest.mark.parametrize(
    ("poller_perm", "bt_auth", "expected_fragment"),
    [
        ("unknown", "not_determined", "Bluetooth permission not_determined"),
        ("unknown", "restricted", "Bluetooth permission restricted"),
        ("unknown", "denied", "Bluetooth permission denied"),
        ("denied", "authorized", "Bluetooth permission denied"),
        ("error", "authorized", "Bluetooth powered off or helper exited with error"),
        ("incompatible", "authorized", "helper missing ble-scan"),
        ("unavailable", "authorized", "helper unavailable"),
    ],
)
def test_checkup_collect_ble_reports_non_granted_or_unavailable_states(
    monkeypatch, poller_perm, bt_auth, expected_fragment,
):
    from diting import ble as ble_mod

    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/diting-tianer")
    monkeypatch.setattr(
        _helper,
        "bluetooth_authorization_status",
        lambda _b: bt_auth,
    )
    monkeypatch.setattr(
        ble_mod,
        "BLEPoller",
        lambda binary, presence_gate_s=0.0: _FakeBLEPoller(
            binary,
            presence_gate_s=presence_gate_s,
            permission_state=poller_perm,
            yield_update=(poller_perm != "unknown"),
        ),
    )

    devices, err = asyncio.run(camera_checkup._collect_ble_devices(duration_s=1.0))
    assert devices == []
    assert err is not None
    assert expected_fragment in err


def test_checkup_collect_ble_clean_when_authorized_and_quiet(monkeypatch):
    from diting import ble as ble_mod

    monkeypatch.setattr(_helper, "find_helper", lambda: "/fake/diting-tianer")
    monkeypatch.setattr(
        _helper,
        "bluetooth_authorization_status",
        lambda _b: "authorized",
    )
    monkeypatch.setattr(
        ble_mod,
        "BLEPoller",
        lambda binary, presence_gate_s=0.0: _FakeBLEPoller(
            binary,
            presence_gate_s=presence_gate_s,
            permission_state="unknown",
            yield_update=False,
        ),
    )

    devices, err = asyncio.run(camera_checkup._collect_ble_devices(duration_s=1.0))
    assert devices == []
    assert err is None


def test_checkup_ble_permission_note_localized_in_zh_and_english_in_json():
    note = (
        "BLE scan unavailable: Bluetooth permission not_determined — run "
        "'diting setup' to grant Bluetooth access to diting-tianer.app"
    )
    prev = i18n.get_lang()
    try:
        i18n.set_lang(i18n.ZH)
        zh_text = checkup_cmd._localize_checkup_text(note)
        assert "BLE 扫描不可用" in zh_text
        assert "等待中" in zh_text
        assert "diting setup" in zh_text
        assert "Bluetooth permission" not in zh_text

        zh_err = checkup_cmd._localize_checkup_text(
            "BLE scan unavailable: Bluetooth powered off or helper exited with error"
        )
        assert "蓝牙可能已关闭" in zh_err

        i18n.set_lang(i18n.EN)
        assert checkup_cmd._localize_checkup_text(note) == note
    finally:
        i18n.set_lang(prev)


def test_scan_human_error_localized_in_zh_while_json_stays_english(monkeypatch, capsys):
    err_msg = (
        "BLE unavailable (Bluetooth permission: not_determined) — "
        "run `diting setup` to grant Bluetooth access to diting-tianer.app"
    )
    prev = i18n.get_lang()
    try:
        i18n.set_lang(i18n.ZH)
        buf = io.StringIO()
        sensors_cmd._print_scan_human(
            {
                "ble": {"error": err_msg, "code": 1},
                "lan": {"error": "not associated; cannot enumerate the LAN", "code": 1},
            },
            chrome=buf,
        )
        out = buf.getvalue()
        assert "BLE 不可用" in out
        assert "等待中" in out
        assert "Bluetooth permission" not in out
        assert "当前未连接 Wi-Fi" in out

        # Verify --json stays stable English under ZH.
        async def _boom(_dur: float):
            raise RuntimeError(err_msg)

        monkeypatch.setattr(sensors_cmd, "_scan_ble", _boom)
        with pytest.raises(SystemExit) as exc:
            asyncio.run(sensors_cmd._run_scan(["--ble", "--json"]))
        assert exc.value.code == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["ble"]["error"] == err_msg
    finally:
        i18n.set_lang(prev)


def test_probe_bluetooth_readonly_maps_states_and_guards_missing_subcommand(monkeypatch):
    assert permission.probe_bluetooth_readonly(None) is None

    monkeypatch.setattr(_helper, "has_bluetooth_authorization_subcommand", lambda _b: False)
    assert permission.probe_bluetooth_readonly("/fake/helper") is None

    monkeypatch.setattr(_helper, "has_bluetooth_authorization_subcommand", lambda _b: True)
    for raw, expected in (
        ("authorized", "granted"),
        ("denied", "denied"),
        ("restricted", "restricted"),
        ("not_determined", "not_determined"),
        ("unknown", None),
    ):
        monkeypatch.setattr(_helper, "bluetooth_authorization_status", lambda _b, r=raw: r)
        assert permission.probe_bluetooth_readonly("/fake/helper") == expected


class _StubWiFiBackend(WiFiBackend):
    name = "Stub"

    def get_connection(self) -> Connection | None:
        return None

    def scan(self) -> list:
        return []

    def permission_state(self) -> str:
        return "denied"


def test_capture_engine_emits_bluetooth_permission_in_session_meta(monkeypatch):
    monkeypatch.setattr(permission, "probe_bluetooth_readonly", lambda _b: "not_determined")
    buf = io.StringIO()
    logger = EventLogger(buf)
    engine = CaptureEngine(
        backend=_StubWiFiBackend(),
        inv=NetworkInventory(),
        logger=logger,
        sensors={"wifi", "ble"},
        ble_helper_path="/fake/diting-tianer",
    )
    engine._setup()

    rows = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]
    meta = next(r for r in rows if r["type"] == "session_meta")
    assert meta["permissions"] == {
        "location": "denied",
        "bluetooth": "not_determined",
    }


def test_analyze_renders_bluetooth_permission_and_ungranted_ble_verdict():
    events = [
        {
            "ts": "2026-12-29T20:00:00+08:00",
            "type": "session_meta",
            "scene": "home",
            "monitors": {
                "wifi": {"active": True},
                "ble": {"active": True, "presence_gate_s": 5.0},
            },
            "permissions": {
                "location": "denied",
                "bluetooth": "not_determined",
            },
        },
    ]
    report = analyze(events)
    prev = i18n.get_lang()
    try:
        i18n.set_lang(i18n.EN)
        en_out = render(report)
        assert "ble: monitored · 0 events → permission required" in en_out
        assert "bluetooth permission: not_determined" in en_out
        assert "ble: monitored · 0 events → none seen" not in en_out

        en_md = render_markdown(report)
        assert "bluetooth permission: not_determined" in en_md

        i18n.set_lang(i18n.ZH)
        zh_out = render(report)
        assert "ble: 监听中 · 0 事件 → 需要蓝牙权限" in zh_out
        assert "蓝牙权限：等待中" in zh_out
        assert "未见设备" not in zh_out
    finally:
        i18n.set_lang(prev)


def test_analyze_keeps_none_seen_when_bluetooth_is_granted():
    events = [
        {
            "ts": "2026-12-29T20:00:00+08:00",
            "type": "session_meta",
            "scene": "home",
            "monitors": {"ble": {"active": True}},
            "permissions": {"bluetooth": "granted"},
        },
    ]
    report = analyze(events)
    prev = i18n.get_lang()
    try:
        i18n.set_lang(i18n.EN)
        en_out = render(report)
        assert "ble: monitored · 0 events → none seen" in en_out
        assert "bluetooth permission: granted" in en_out

        i18n.set_lang(i18n.ZH)
        zh_out = render(report)
        assert "ble: 监听中 · 0 事件 → 未见设备" in zh_out
        assert "蓝牙权限：已授权" in zh_out
    finally:
        i18n.set_lang(prev)
