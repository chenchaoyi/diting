"""Wave 9 regression tests — Round 5 clean-room convergence fixes."""

from __future__ import annotations

import json
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import ble, camera_checkup, cli
from diting.capture import CaptureEngine
from diting.events import BLEDeviceSeenEvent
from diting.latency import LatencyPoller, LatencySample
from diting.threats import ThreatEngine


# ---------- P1: End-to-end AirPods 0x12 classification & checkup ----------

def test_airpods_find_my_0x12_end_to_end_via_ble_poller_not_flagged_as_tracker() -> None:
    """An unnamed AirPods Find My 0x12 beacon (status byte 0x30 -> kind 3)
    parsed through BLEPoller.update_from_line() must classify as AirPods/Audio
    (never AirTag) and produce no tracker finding in assess_ble_surveillance(),
    even across a follow-up SCAN_RSP naming packet — while a genuine AirTag
    (status byte 0x10 -> kind 1) still triggers HIGH tracker."""
    devices: dict[str, ble.BLEDevice] = {}
    vendors = ble.load_vendors()
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Unnamed AirPods Find My beacon (0x4c00 0x12 len=0x19 status=0x30 ...)
    ble.update_from_line(
        devices,
        json.dumps({
            "id": "airpods-uuid-1",
            "rssi": -42,
            "connectable": False,
            "manufacturer_id": 0x004C,
            "manufacturer_hex": "4c00121930" + "bb" * 24,
        }),
        vendors=vendors,
        now=t0,
    )
    airpods = devices["airpods-uuid-1"]
    assert airpods.type == "AirPods"
    assert airpods.device_class == "Audio"
    assert camera_checkup.assess_ble_surveillance(airpods) is None

    # 2. Delayed SCAN_RSP adds personalized AirPods name
    ble.update_from_line(
        devices,
        json.dumps({
            "id": "airpods-uuid-1",
            "rssi": -40,
            "connectable": False,
            "name": "Chaoyi's AirPods Pro",
            "manufacturer_id": 0x004C,
            "manufacturer_hex": "4c00121930" + "bb" * 24,
        }),
        vendors=vendors,
        now=t0 + timedelta(seconds=2),
    )
    airpods_named = devices["airpods-uuid-1"]
    assert camera_checkup.assess_ble_surveillance(airpods_named) is None

    # 3. Genuine AirTag (status byte 0x10 -> kind 1) still classifies as AirTag & HIGH tracker
    ble.update_from_line(
        devices,
        json.dumps({
            "id": "airtag-uuid-1",
            "rssi": -55,
            "connectable": False,
            "manufacturer_id": 0x004C,
            "manufacturer_hex": "4c00121910" + "aa" * 24,
        }),
        vendors=vendors,
        now=t0,
    )
    airtag = devices["airtag-uuid-1"]
    assert airtag.type == "AirTag"
    finding = camera_checkup.assess_ble_surveillance(airtag)
    assert finding is not None
    assert finding.category == "tracker"
    assert finding.confidence == "high"

    # 4. Defence-in-depth: even if a synthetic BLEDevice carries type="AirTag"
    # alongside an AirPods name or AirPods 0x12 payload, checkup suppresses it.
    stale_airpods = ble.BLEDevice(
        identifier="stale-ap",
        name="Chaoyi's AirPods Pro",
        rssi_dbm=-40,
        rssi_smooth=-40,
        vendor="Apple",
        vendor_id=0x004C,
        services=(),
        is_connectable=False,
        first_seen=t0,
        last_seen=t0,
        ad_count=1,
        type="AirTag",
        device_class="Tracker",
        manufacturer_hex="4c00121930" + "cc" * 24,
    )
    assert camera_checkup.assess_ble_surveillance(stale_airpods) is None


# ---------- P2-1: LatencyPoller thread-safe deque rebind ----------

def test_latency_poller_rebinds_wan_deque_on_ip_change() -> None:
    """Changing WAN IP must rebind self._history['wan'] to a new deque rather
    than mutating the existing deque in place, so concurrent iteration in
    aggregate('wan') never raises RuntimeError."""
    ips = iter(["1.1.1.1", "8.8.8.8"])
    poller = LatencyPoller(
        gateway_ip="192.168.1.1",
        dns_resolver=lambda _gw: next(ips),
    )
    assert poller._resolve_and_update_wan() == "1.1.1.1"
    old_deque = poller._history["wan"]
    old_deque.append(
        LatencySample(
            target="wan",
            target_ip="1.1.1.1",
            rtt_ms=12.0,
            lost=False,
            ts=datetime.now(timezone.utc),
        )
    )
    assert isinstance(old_deque, deque)

    assert poller._resolve_and_update_wan() == "8.8.8.8"
    assert poller._history["wan"] is not old_deque
    assert len(poller._history["wan"]) == 0
    # Old deque still intact for any concurrent iterator holding a reference.
    assert len(old_deque) == 1


# ---------- P2-2: No back-dated BLEDeviceSeenEvent after short flap ----------

def test_ble_poller_short_flap_staying_past_600s_does_not_emit_backdated_seen() -> None:
    """If a static-UUID device departs at t1, returns inside the 600 s cooldown
    at t1+30s (suppressed flap), and stays active past t1+600s, _detect_transitions
    must NOT emit a back-dated BLEDeviceSeenEvent with timestamp t1+30s."""
    poller = ble.BLEPoller("/fake/helper", presence_gate_s=0.0, ttl_s=60.0)
    vendors = ble.load_vendors()
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    line = json.dumps({
        "id": "static-dev-1",
        "rssi": -55,
        "connectable": True,
        "name": "Desk Sensor",
    })

    ble.update_from_line(poller._devices, line, vendors=vendors, now=t0)
    poller._detect_transitions(now=t0)
    evs0 = poller.drain_transitions()
    assert any(isinstance(e, BLEDeviceSeenEvent) for e in evs0)

    # Depart at t0 + 90s
    t1 = t0 + timedelta(seconds=90)
    poller._detect_transitions(now=t1)
    poller.drain_transitions()
    assert "static-dev-1" in poller._departed_identifiers

    # Short flap back at t1 + 30s (suppressed)
    t_flap = t1 + timedelta(seconds=30)
    ble.update_from_line(poller._devices, line, vendors=vendors, now=t_flap)
    poller._detect_transitions(now=t_flap)
    evs_flap = poller.drain_transitions()
    assert not any(isinstance(e, BLEDeviceSeenEvent) for e in evs_flap)

    # Device stays continuously active past t1 + 650s
    t_later = t1 + timedelta(seconds=650)
    ble.update_from_line(poller._devices, line, vendors=vendors, now=t_later)
    poller._detect_transitions(now=t_later)
    evs_later = poller.drain_transitions()
    assert not any(isinstance(e, BLEDeviceSeenEvent) for e in evs_later)


# ---------- P2-3: Headless CaptureEngine feeds ThreatEngine on network_change ----------

def test_capture_engine_network_change_feeds_active_ble_to_threat_engine() -> None:
    engine = CaptureEngine(
        SimpleNamespace(),
        {},
        logger=SimpleNamespace(
            emit_network_change=lambda ev: None,
            _stable_id=lambda fkey: fkey,
        ),
        sensors=("wifi", "ble"),
    )
    threat_engine = ThreatEngine()
    engine._threat_engine = threat_engine
    engine._latest_connection = SimpleNamespace(ssid="CafeWiFi", bssid="aa:bb:cc:dd:ee:02")
    t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    tracker = ble.BLEDevice(
        identifier="airtag-follow-1",
        name=None,
        rssi_dbm=-50,
        rssi_smooth=-50,
        vendor="Apple",
        vendor_id=0x004C,
        services=(),
        is_connectable=False,
        first_seen=t0,
        last_seen=t0,
        ad_count=1,
        type="AirTag",
        device_class="Tracker",
        manufacturer_hex="4c00121910" + "dd" * 24,
    )
    engine._latest_ble = [tracker]

    observed_calls: list[list[dict]] = []
    orig_observe_active = threat_engine.observe_active_ble

    def _spy(payloads):
        observed_calls.append(list(payloads))
        orig_observe_active(payloads)

    threat_engine.observe_active_ble = _spy  # type: ignore[method-assign]
    engine._fire_network_change(
        previous_router_ip="192.168.1.1",
        new_router_ip="10.0.0.1",
        previous_ssid="HomeWiFi",
        previous_bssid="aa:bb:cc:dd:ee:01",
    )
    assert len(observed_calls) == 1
    assert observed_calls[0][0]["identifier"] == "airtag-follow-1"
    assert observed_calls[0][0]["device_type"] == "AirTag"


# ---------- P2-4: companion status/camera clean exit on corrupt state ----------

def test_companion_status_and_camera_exit_1_cleanly_on_corrupt_state(
    tmp_path: Path, monkeypatch, capsys,
) -> None:
    state_file = tmp_path / "diting-companion.json"
    state_file.write_text("{broken-json", encoding="utf-8")
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))

    with pytest.raises(SystemExit) as ei_status:
        cli._companion_status(json_mode=True)
    assert ei_status.value.code == 1
    err_doc = json.loads(capsys.readouterr().err)
    assert err_doc["code"] == 1

    with pytest.raises(SystemExit) as ei_cam:
        cli._companion_camera(["status", "--json"])
    assert ei_cam.value.code == 1
    err_doc2 = json.loads(capsys.readouterr().err)
    assert err_doc2["code"] == 1
