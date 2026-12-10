"""Tests for Phase 4B Desktop: mobile feedback commands & silent LAN snapshot sync."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from diting.companion import runtime
from diting.companion.camera import CameraSessionDriver
from diting.companion.crypto import open_envelope, seal_command
from diting.companion.lan_bridge import (
    LanSnapshotThrottle,
    build_lan_snapshot_payload,
)
from diting.companion.protocol.apns import coarse_category
from diting.companion.protocol.errors import ProtocolError
from diting.companion.protocol.events_schema import validate_event
from diting.companion.protocol.messages import build_command_schema, validate_command
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState
from diting.familiarity import FIRST_TIME, HABITUAL, FamiliarityStore


def test_protocol_validates_feedback_commands_and_lan_snapshot():
    ts = "2026-06-01T10:00:00+08:00"
    trust_cmd = {
        "cmd": "familiarity.trust",
        "cmd_id": "fb-1",
        "exp": ts,
        "args": {"key": "ble:0157a1b2c3d4", "kind": "ble"},
    }
    mute_cmd = {
        "cmd": "alert.mute",
        "cmd_id": "fb-2",
        "exp": ts,
        "args": {"code": "rf_stir", "duration_s": 3600},
    }
    assert validate_command(trust_cmd) == trust_cmd
    assert validate_command(mute_cmd) == mute_cmd

    schema = build_command_schema()
    enum = schema["properties"]["cmd"]["enum"]
    assert "familiarity.trust" in enum
    assert "alert.mute" in enum

    with pytest.raises(ProtocolError):
        validate_command({"cmd": "unknown.cmd", "cmd_id": "x", "exp": ts})

    snap = {
        "ts": ts,
        "type": "lan_snapshot",
        "subnet": "192.168.1.0/24",
        "gateway_ip": "192.168.1.1",
        "ssid": "Home",
        "hosts": [
            {"ip": "192.168.1.1", "mac": "aa:bb:cc:dd:ee:01", "vendor": "Apple, Inc."}
        ],
    }
    assert validate_event(snap) == snap
    # Silent sync: never maps to an APNs push category.
    assert coarse_category("lan_snapshot") is None


def test_familiarity_trust_and_mute_persist_across_reload(tmp_path):
    path = tmp_path / "fam.json"
    t0 = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    store = FamiliarityStore(path)
    assert store.observe_seen("lan:aa:bb:cc:dd:ee:ff", "lan", t0) == FIRST_TIME

    store.mark_trusted("lan:aa:bb:cc:dd:ee:ff", kind="lan", now=t0)
    store.mute("alert:rf_stir", duration_s=3600, now=t0)
    store.flush(t0)

    reloaded = FamiliarityStore(path)
    assert reloaded.is_trusted("lan:aa:bb:cc:dd:ee:ff")
    assert reloaded.observe_seen("lan:aa:bb:cc:dd:ee:ff", "lan", t0 + timedelta(minutes=5)) == HABITUAL
    assert reloaded.is_muted("alert:rf_stir", now=t0 + timedelta(minutes=30))
    assert not reloaded.is_muted("alert:rf_stir", now=t0 + timedelta(hours=2))


def test_push_policy_suppresses_muted_alerts(tmp_path):
    store = FamiliarityStore(tmp_path / "fam.json")
    now_dt = datetime.now().astimezone()
    store.mute("alert:rf_stir", duration_s=3600, now=now_dt)
    store.mute("alert:evil_twin", duration_s=3600, now=now_dt)

    policy = PushPolicy(familiarity=store)
    stir_payload = {
        "type": "rf_stir",
        "confidence": "high",
        "location": "desk",
        "bssid": "aa:bb:cc:dd:ee:01",
    }
    evil_payload = {
        "type": "insight",
        "code": "evil_twin",
        "severity": "critical",
    }
    other_payload = {
        "type": "insight",
        "code": "new_device_cluster",
        "severity": "note",
    }
    assert not policy.should_push(stir_payload, now=100.0)
    assert not policy.should_push(evil_payload, now=100.0)
    assert policy.should_push(other_payload, now=100.0)


def test_apply_feedback_command_trusts_and_mutes(tmp_path):
    store = FamiliarityStore(tmp_path / "fam.json")
    t0 = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)

    assert runtime.apply_feedback_command(
        {"cmd": "familiarity.trust", "args": {"key": "ble:0157deadbeef", "kind": "ble"}},
        familiarity=store,
        now=t0,
    )
    assert store.is_trusted("ble:0157deadbeef")

    assert runtime.apply_feedback_command(
        {"cmd": "alert.mute", "args": {"code": "latency_spike", "duration_s": 7200}},
        familiarity=store,
        now=t0,
    )
    assert store.is_muted("alert:latency_spike", now=t0 + timedelta(hours=1))
    assert not store.is_muted("alert:latency_spike", now=t0 + timedelta(hours=3))

    # Sending alert.mute with duration_s <= 0 clears an active mute immediately.
    assert runtime.apply_feedback_command(
        {"cmd": "alert.mute", "args": {"code": "latency_spike", "duration_s": 0}},
        familiarity=store,
        now=t0 + timedelta(minutes=10),
    )
    assert not store.is_muted("alert:latency_spike", now=t0 + timedelta(minutes=15))
    # Clearing a non-muted rule is a safe no-op returning False.
    assert not runtime.apply_feedback_command(
        {"cmd": "alert.mute", "args": {"code": "latency_spike", "duration_s": 0}},
        familiarity=store,
        now=t0 + timedelta(minutes=20),
    )


def test_driver_dispatches_feedback_commands_with_replay_guard(tmp_path):
    st = PairingState.generate("https://r.example")
    st.camera_enabled = False
    tz = timezone(timedelta(hours=8))
    now_dt = datetime(2026, 6, 1, 10, 0, tzinfo=tz)

    trust_env = seal_command(
        st.key_bytes(),
        channel=st.channel,
        seq=1,
        ts=now_dt.isoformat(),
        command={
            "cmd": "familiarity.trust",
            "cmd_id": "t-1",
            "exp": (now_dt + timedelta(seconds=60)).isoformat(),
            "args": {"key": "lan:11:22:33:44:55:66"},
        },
    )
    cam_env = seal_command(
        st.key_bytes(),
        channel=st.channel,
        seq=2,
        ts=now_dt.isoformat(),
        command={
            "cmd": "camera.start",
            "cmd_id": "c-1",
            "exp": (now_dt + timedelta(seconds=60)).isoformat(),
        },
    )

    batches = [
        [trust_env, cam_env],
        [trust_env],  # replayed cmd_id must be ignored
    ]

    def get_tx(url, headers):
        envs = batches.pop(0) if batches else []
        return json.dumps({"envelopes": envs}).encode()

    client = RelayClient(
        st.relay_url,
        st.channel,
        st.relay_token(),
        transport=lambda u, h, b: 200,
        get_transport=get_tx,
    )
    sink = CompanionSink(st, client, PushPolicy())
    received: list[dict] = []
    cam_opened = []

    driver = CameraSessionDriver(
        sink,
        lambda **_kw: cam_opened.append(True) or None,
        now=lambda: now_dt,
        on_command=received.append,
        camera_allowed=lambda: st.camera_enabled,
    )
    driver.tick()
    driver.tick()

    assert len(received) == 1
    assert received[0]["cmd"] == "familiarity.trust"
    assert cam_opened == []  # camera.start refused while camera_enabled is False


@dataclass
class _FakeHost:
    ip: str
    mac: str
    vendor: str | None = None
    device_class: str | None = None
    hostname: str | None = None
    bonjour_name: str | None = None
    is_gateway: bool = False
    is_self: bool = False


def test_lan_snapshot_builder_and_throttle_emit_silently():
    st = PairingState.generate("https://r.example")
    posted: list[tuple[dict[str, str], bytes]] = []

    def post_tx(url, headers, body):
        posted.append((headers, body))
        return 200

    client = RelayClient(st.relay_url, st.channel, st.relay_token(), transport=post_tx)
    sink = CompanionSink(st, client, PushPolicy())

    clock = [100.0]
    throttle = LanSnapshotThrottle(
        resync_interval_s=300.0,
        change_min_gap_s=30.0,
        monotonic=lambda: clock[0],
    )
    hosts = [
        _FakeHost(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:01", vendor="Apple, Inc.", device_class="router", is_gateway=True),
        _FakeHost(ip="192.168.1.42", mac="DE:AD:BE:EF:00:01", vendor="Apple, Inc.", device_class="laptop", bonjour_name="MacBook", is_self=True),
    ]
    payload = build_lan_snapshot_payload(
        hosts, subnet="192.168.1.0/24", gateway_ip="192.168.1.1", ssid="Home",
    )
    validate_event(payload)

    assert throttle.maybe_publish(sink, payload) is True
    # Identical payload within 300s is suppressed.
    clock[0] = 150.0
    assert throttle.maybe_publish(sink, payload) is False
    # Changed host list within change_min_gap (30s) is suppressed, after 30s emits.
    changed = build_lan_snapshot_payload(
        hosts + [_FakeHost(ip="192.168.1.50", mac="11:22:33:44:55:66", vendor="Sony")],
        subnet="192.168.1.0/24",
        gateway_ip="192.168.1.1",
    )
    clock[0] = 120.0
    assert throttle.maybe_publish(sink, changed) is False
    clock[0] = 140.0
    assert throttle.maybe_publish(sink, changed) is True

    sink.flush()
    assert len(posted) == 2
    headers, raw_body = posted[0]
    # Silent sync: no X-Diting-Category header and no push sibling.
    assert "X-Diting-Category" not in headers
    body_obj = json.loads(raw_body.decode())
    assert "push" not in body_obj
    decoded = open_envelope(st.key_bytes(), body_obj)
    assert decoded["type"] == "lan_snapshot"
    assert len(decoded["hosts"]) == 2
