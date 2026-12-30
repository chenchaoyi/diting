"""Stage 2 regression & invariant tests: companion-protocol v4, fail-closed LAN
actions, FamiliarityStore aliases/tri-state trust, OutageTracker + `diting
outages`, and interactive `LANDetailScreen` actions."""

from __future__ import annotations

import asyncio
import json
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from diting.companion.lan_bridge import build_lan_snapshot_payload
from diting.companion.protocol.apns import coarse_category
from diting.companion.protocol.errors import ProtocolError
from diting.companion.protocol.events_schema import validate_event
from diting.companion.protocol.messages import ALLOWED_COMMANDS, validate_command
from diting.companion.protocol.version import (
    PROTOCOL_VERSION,
    SUPPORTED_VERSIONS,
    envelope_version_for,
)
from diting.companion.runtime import (
    apply_control_command,
    build_checkup_result_payload,
    build_command_ack_payload,
    build_desktop_status_payload,
)
from diting.familiarity import FamiliarityStore
from diting.lan_actions import (
    OpenPort,
    build_wol_packet,
    is_ip_in_active_private_lan,
    scan_common_ports,
)
from diting.outage_log import OutageStore, OutageTracker, summarize_outages


# ---------- 1. Companion Protocol v4 & Relay Parity ----------


def test_protocol_v4_silent_events_validate_and_stamp_v4():
    status = build_desktop_status_payload(
        online=True,
        link_state="associated",
        scene="home",
        lan_count=4,
        ble_count=7,
        camera_enabled=False,
        ssid="HomeWiFi",
        gateway_rtt_ms=2.4,
        wan_rtt_ms=14.1,
        wan_loss_pct=0.0,
        recent_outages=1,
    )
    checkup = build_checkup_result_payload(
        ok=True,
        score=95,
        checks=[{"id": "link", "status": "ok"}],
        ssid="HomeWiFi",
        cmd_id="cmd-1",
    )
    ack = build_command_ack_payload(
        cmd_id="cmd-1",
        cmd="checkup.run",
        ok=True,
        message="done",
    )
    for ev in (status, checkup, ack):
        assert validate_event(ev) is ev
        assert envelope_version_for(ev["type"]) == 4
        assert coarse_category(ev["type"]) is None


@pytest.mark.parametrize(
    "cmd_name",
    ["lan.refresh", "lan.wol", "device.alias", "checkup.run", "lan.port_scan"],
)
def test_protocol_v4_control_commands_validate(cmd_name: str):
    assert cmd_name in ALLOWED_COMMANDS
    cmd = {
        "cmd": cmd_name,
        "cmd_id": f"id-{cmd_name}",
        "exp": "2026-12-30T12:00:00+08:00",
        "args": {},
    }
    assert validate_command(cmd) is cmd


def test_protocol_v4_rejects_unknown_command():
    with pytest.raises(ProtocolError):
        validate_command(
            {
                "cmd": "shell.exec",
                "cmd_id": "bad",
                "exp": "2026-12-30T12:00:00+08:00",
            }
        )


def test_relay_supported_versions_matches_desktop_protocol_version():
    root = Path(__file__).resolve().parent.parent
    expected = ", ".join(str(v) for v in sorted(SUPPORTED_VERSIONS))
    for rel in ("relay/src/index.js", "relay/src/channel_hub.js"):
        src = (root / rel).read_text(encoding="utf-8")
        assert f"new Set([{expected}])" in src, (
            f"{rel} SUPPORTED_VERSIONS drifted from desktop {sorted(SUPPORTED_VERSIONS)}"
        )
    assert PROTOCOL_VERSION == 4


# ---------- 2. FamiliarityStore Aliases & Tri-State Trust ----------


def test_familiarity_alias_and_tristate_trust_persist_and_pin(tmp_path: Path):
    store_path = tmp_path / "fam.json"
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    old = now - timedelta(days=90)

    store = FamiliarityStore(store_path)
    store.set_alias("lan:aa:bb:cc:dd:ee:01", "Living Room TV", now=old)
    store.set_trust_state("lan:aa:bb:cc:dd:ee:01", "suspicious", now=old)
    store.set_trust_state("lan:aa:bb:cc:dd:ee:02", "confirmed", now=old)
    store.flush(now=now)

    reloaded = FamiliarityStore(store_path)
    assert reloaded.alias_for("lan:aa:bb:cc:dd:ee:01") == "Living Room TV"
    assert reloaded.trust_state_for("lan:aa:bb:cc:dd:ee:01") == "suspicious"
    assert not reloaded.is_trusted("lan:aa:bb:cc:dd:ee:01")
    assert reloaded.trust_state_for("lan:aa:bb:cc:dd:ee:02") == "confirmed"
    assert reloaded.is_trusted("lan:aa:bb:cc:dd:ee:02")

    @dataclass
    class _FakeHost:
        ip: str
        mac: str
        vendor: str = "Apple"
        device_class: str = "tv"
        hostname: str | None = None
        bonjour_name: str | None = None
        is_gateway: bool = False
        is_self: bool = False

    snap = build_lan_snapshot_payload(
        [_FakeHost("192.168.1.50", "AA:BB:CC:DD:EE:01")],
        subnet="192.168.1.0/24",
        gateway_ip="192.168.1.1",
        ssid="HomeWiFi",
        familiarity=reloaded,
    )
    assert snap["hosts"][0]["alias"] == "Living Room TV"
    assert snap["hosts"][0]["trust_state"] == "suspicious"


# ---------- 3. Fail-Closed LAN Actions (WoL + Port Scan) ----------


def test_build_wol_packet_valid_unicast():
    pkt = build_wol_packet("AA:BB:CC:DD:EE:01")
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    assert pkt[6:] == bytes.fromhex("aabbccddee01") * 16


@pytest.mark.parametrize(
    "bad_mac",
    [
        "ff:ff:ff:ff:ff:ff",  # broadcast
        "00:00:00:00:00:00",  # all zero
        "01:00:5e:00:00:01",  # IPv4 multicast (LSB=1)
        "33:33:00:00:00:01",  # IPv6 multicast (LSB=1)
        "not-a-mac",
        "aa:bb:cc",
        "",
    ],
)
def test_build_wol_packet_rejects_invalid_and_multicast_macs(bad_mac: str):
    with pytest.raises(ValueError):
        build_wol_packet(bad_mac)


@pytest.mark.parametrize(
    ("target", "active", "expected"),
    [
        ("192.168.10.42", "192.168.10.0/24", True),
        ("10.0.5.99", "10.0.5.1", True),
        ("8.8.8.8", "192.168.10.0/24", False),        # public IP
        ("127.0.0.1", "127.0.0.1", False),            # loopback
        ("169.254.1.5", "169.254.1.1", False),        # link-local
        ("192.168.20.42", "192.168.10.0/24", False),  # foreign private subnet
        ("192.168.10.0", "192.168.10.0/24", False),   # network address
        ("192.168.10.255", "192.168.10.0/24", False), # broadcast address
        ("192.168.10.42", None, False),               # unknown active subnet
    ],
)
def test_is_ip_in_active_private_lan_gate(
    target: str, active: str | None, expected: bool,
):
    assert is_ip_in_active_private_lan(target, active) is expected


def test_scan_common_ports_refuses_foreign_or_public_ip():
    with pytest.raises(ValueError, match="port scan refused"):
        asyncio.run(
            scan_common_ports("8.8.8.8", allowed_subnet="192.168.10.0/24")
        )


# ---------- 4. Companion v4 Command Dispatch & Acks ----------


class _FakeSink:
    def __init__(self) -> None:
        self.silent: list[dict[str, Any]] = []

    def offer_silent(self, payload: dict[str, Any]) -> bool:
        self.silent.append(payload)
        return True


def test_apply_control_command_handles_all_v4_verbs_and_emits_acks(tmp_path: Path):
    store = FamiliarityStore(tmp_path / "fam.json")
    sink = _FakeSink()
    wol_calls: list[str] = []
    refreshed: list[bool] = []
    scanned: list[tuple[str, str]] = []

    # 1. device.alias
    ack1 = apply_control_command(
        {
            "cmd": "device.alias",
            "cmd_id": "c-alias",
            "args": {"mac": "AA:BB:CC:DD:EE:01", "alias": "NAS", "trust_state": "confirmed"},
        },
        familiarity=store,
        sink=sink,
    )
    assert ack1["ok"] is True
    assert store.alias_for("lan:aa:bb:cc:dd:ee:01") == "NAS"
    assert store.trust_state_for("lan:aa:bb:cc:dd:ee:01") == "confirmed"

    # 2. lan.wol valid vs multicast fail-closed
    ack2 = apply_control_command(
        {"cmd": "lan.wol", "cmd_id": "c-wol-ok", "args": {"mac": "aa:bb:cc:dd:ee:01"}},
        sink=sink,
        wol_sender=wol_calls.append,
    )
    assert ack2["ok"] is True
    assert wol_calls == ["aa:bb:cc:dd:ee:01"]

    ack_bad_wol = apply_control_command(
        {"cmd": "lan.wol", "cmd_id": "c-wol-bad", "args": {"mac": "ff:ff:ff:ff:ff:ff"}},
        sink=sink,
    )
    assert ack_bad_wol["ok"] is False

    # 3. lan.port_scan refuses public IP without invoking scanner, allows local LAN
    ack_bad_scan = apply_control_command(
        {"cmd": "lan.port_scan", "cmd_id": "c-scan-bad", "args": {"ip": "8.8.8.8"}},
        sink=sink,
        active_subnet_provider=lambda: "192.168.10.0/24",
        port_scanner=lambda ip, sub: scanned.append((ip, sub)) or [],
    )
    assert ack_bad_scan["ok"] is False
    assert scanned == []

    ack_ok_scan = apply_control_command(
        {"cmd": "lan.port_scan", "cmd_id": "c-scan-ok", "args": {"ip": "192.168.10.42"}},
        sink=sink,
        active_subnet_provider=lambda: "192.168.10.0/24",
        port_scanner=lambda ip, sub: [OpenPort(22, "SSH"), OpenPort(443, "HTTPS")],
    )
    assert ack_ok_scan["ok"] is True
    assert ack_ok_scan["detail"]["open_ports"] == [
        {"port": 22, "service": "SSH"},
        {"port": 443, "service": "HTTPS"},
    ]

    # 4. lan.refresh & checkup.run
    ack_ref = apply_control_command(
        {"cmd": "lan.refresh", "cmd_id": "c-ref", "args": {}},
        sink=sink,
        on_lan_refresh=lambda: refreshed.append(True),
    )
    assert ack_ref["ok"] is True
    assert refreshed == [True]

    ack_chk = apply_control_command(
        {"cmd": "checkup.run", "cmd_id": "c-chk", "args": {}},
        sink=sink,
        on_checkup_run=lambda cid: build_checkup_result_payload(
            ok=True, score=98, checks=[], cmd_id=cid,
        ),
    )
    assert ack_chk["ok"] is True
    assert any(ev["type"] == "checkup_result" and ev["cmd_id"] == "c-chk" for ev in sink.silent)
    assert all(validate_event(ev) is ev for ev in sink.silent)


# ---------- 5. Outage Tracker, Store & CLI ----------


def test_outage_tracker_ignores_single_drop_and_logs_sustained_burst(
    tmp_path: Path, monkeypatch, capsys,
):
    log_file = tmp_path / "outages.jsonl"
    store = OutageStore(log_file)
    tracker = OutageTracker(store, loss_threshold=3)
    t0 = datetime.now(timezone.utc) - timedelta(minutes=5)

    # Single drop followed by reply -> NO outage recorded.
    assert tracker.observe_sample(target="wan", lost=True, ts=t0) is None
    assert tracker.observe_sample(target="wan", lost=False, ts=t0 + timedelta(seconds=1)) is None
    assert store.read_recent(days=7) == []

    # Three consecutive losses followed by reply -> 1 outage recorded.
    assert tracker.observe_sample(target="wan", lost=True, ts=t0 + timedelta(seconds=10), ssid="HomeWiFi") is None
    assert tracker.observe_sample(target="wan", lost=True, ts=t0 + timedelta(seconds=11), ssid="HomeWiFi") is None
    assert tracker.observe_sample(target="wan", lost=True, ts=t0 + timedelta(seconds=12), ssid="HomeWiFi") is None
    rec = tracker.observe_sample(target="wan", lost=False, ts=t0 + timedelta(seconds=15), ssid="HomeWiFi")
    assert rec is not None
    assert rec.target == "wan"
    assert rec.duration_s == pytest.approx(5.0)
    assert rec.ssid == "HomeWiFi"

    # File permissions must be owner-only 0600.
    mode = stat.S_IMODE(log_file.stat().st_mode)
    assert mode == 0o600

    # CLI `diting outages --json` returns the persisted record.
    monkeypatch.setenv("DITING_OUTAGE_LOG", str(log_file))
    from diting.cli.outages_cmd import _run_outages

    _run_outages(["--days", "7", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["total_downtime_s"] == pytest.approx(5.0)
    assert payload["outages"][0]["ssid"] == "HomeWiFi"

    # Summary helper bounds uptime cleanly.
    summary = summarize_outages([rec], days=1.0)
    assert 99.0 < summary["uptime_pct"] < 100.0


def test_outage_tracker_logs_wifi_disassociation(tmp_path: Path):
    store = OutageStore(tmp_path / "outages.jsonl")
    tracker = OutageTracker(store)
    t0 = datetime.now(timezone.utc) - timedelta(minutes=2)

    assert tracker.observe_link_state(state="disassociated", ts=t0, ssid="HomeWiFi") is None
    rec = tracker.observe_link_state(
        state="associated", ts=t0 + timedelta(seconds=12), ssid="HomeWiFi",
    )
    assert rec is not None
    assert rec.target == "wifi"
    assert rec.cause == "disassociated"
    assert rec.duration_s == pytest.approx(12.0)


# ---------- 6. LANDetailScreen Interactive Actions ----------


def test_lan_detail_screen_trust_cycle_and_random_mac_wol_guard(tmp_path: Path):
    from diting.lan import LANHost
    from diting.tui.detail_modals import LANDetailScreen

    fam = FamiliarityStore(tmp_path / "fam.json")
    fam.set_alias("lan:aa:bb:cc:dd:ee:01", "Office NAS")
    now = datetime.now(timezone.utc)
    host = LANHost(
        mac="aa:bb:cc:dd:ee:01",
        ip="192.168.1.42",
        vendor="Synology",
        hostname="nas.local",
        bonjour_name=None,
        bonjour_services=(),
        is_gateway=False,
        is_self=False,
        first_seen=now,
        last_seen=now,
        is_randomised_mac=False,
    )
    screen = LANDetailScreen(
        host=host, familiarity=fam, allowed_subnet="192.168.1.0/24",
    )
    # Body includes Alias & Trust rows before any press.
    body_text = "\n".join(str(r) for r in screen._render_body().renderables)
    assert "Office NAS" in body_text

    # Cycle trust: unconfirmed -> confirmed -> suspicious -> unconfirmed.
    screen.action_cycle_trust()
    assert fam.trust_state_for("lan:aa:bb:cc:dd:ee:01") == "confirmed"
    screen.action_cycle_trust()
    assert fam.trust_state_for("lan:aa:bb:cc:dd:ee:01") == "suspicious"
    screen.action_cycle_trust()
    assert fam.trust_state_for("lan:aa:bb:cc:dd:ee:01") == "unconfirmed"

    # Randomised MAC refuses WoL gracefully.
    rand_host = LANHost(
        mac="02:11:22:33:44:55",
        ip="192.168.1.99",
        vendor=None,
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        is_gateway=False,
        is_self=False,
        first_seen=now,
        last_seen=now,
        is_randomised_mac=True,
    )
    rand_screen = LANDetailScreen(host=rand_host, familiarity=fam)
    rand_screen.action_send_wol()
    assert rand_screen._action_status is not None
    assert rand_screen._action_style == "yellow"
