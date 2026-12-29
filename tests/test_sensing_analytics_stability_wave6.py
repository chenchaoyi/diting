"""Regression tests for Wave 6 sensing, analytics, checkup, and 24x7 stability fixes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from diting.analysis.aggregators import analyze
from diting.ble import BLEDevice, BLEPoller
from diting.camera_checkup import assess_ble_surveillance
from diting.cli.sensors_cmd import _format_scan_row
from diting.event_log import EventLogger
from diting.events import BLEDeviceSeenEvent
from diting.familiarity import FamiliarityStore, familiarity_key
from diting.insights import InsightEngine
from diting.latency import LatencyPoller
from diting.models import Connection
from diting.network import lookup_ap_vendor
from diting.oui import _load_oui_cached
from diting.threats import ThreatEngine


def test_checkup_ignores_airpods_findmy_and_connected_peripherals():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # 1) Named AirPods Pro broadcasting Find My 0x12 len 25 (real-world false positive!)
    airpods_named = BLEDevice(
        identifier="3811036f-5891-5f7a-fb26-90978db2421a",
        name="Chaoyi’s AirPods Pro",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-35,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=5,
        manufacturer_hex="4c00121910" + "aa" * 24,
    )
    assert assess_ble_surveillance(airpods_named) is None

    # 2) Unnamed Apple 0x12 len 25 with status byte bits 4..5 == 3 (0x30 = AirPods)
    airpods_status = BLEDevice(
        identifier="airpods-status-id",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-48,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=3,
        manufacturer_hex="4c00121930" + "bb" * 24,
    )
    assert assess_ble_surveillance(airpods_status) is None

    # 3) Real AirTag (status byte bits 4..5 == 1, 0x10) still triggers HIGH tracker!
    real_airtag = BLEDevice(
        identifier="real-airtag-id",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-62,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=3,
        manufacturer_hex="4c00121910" + "cc" * 24,
    )
    finding = assess_ble_surveillance(real_airtag)
    assert finding is not None
    assert finding.category == "tracker"
    assert finding.confidence == "high"


def test_scan_lan_human_row_shows_role_class_vendor_and_mac():
    row = _format_scan_row(
        "lan",
        {
            "ip": "11.10.160.160",
            "mac": "84:2f:57:9b:15:59",
            "vendor": "Apple",
            "device_class": "laptop",
            "is_self": True,
            "is_gateway": False,
            "is_randomised_mac": False,
        },
    )
    assert "11.10.160.160" in row
    assert "this Mac" in row
    assert "[laptop]" in row
    assert "Apple" in row
    assert "84:2f:57:9b:15:59" in row


def test_ble_poller_rearrival_cooldown_clamped_dwell_and_short_findmy_guard():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    poller = BLEPoller("/fake", ttl_s=30.0, presence_gate_s=0.0)

    # Static UUID arrives -> leaves -> returns after 12 min (> 600s cooldown) -> fresh seen!
    poller._devices["STATIC-1"] = BLEDevice(
        identifier="STATIC-1", name="Tile Mate", vendor="Tile", vendor_id=0x0059,
        services=(), rssi_dbm=-60, is_connectable=True,
        first_seen=t0, last_seen=t0, ad_count=2,
    )
    poller._detect_transitions(t0 + timedelta(seconds=1))
    assert len(poller.drain_transitions()) == 1

    poller._detect_transitions(t0 + timedelta(seconds=40))
    lefts = poller.drain_transitions()
    assert len(lefts) == 1
    assert lefts[0].seen_for_seconds >= 0.0

    # Return 12 minutes later
    t_ret = t0 + timedelta(minutes=12)
    poller._devices["STATIC-1"] = BLEDevice(
        identifier="STATIC-1", name="Tile Mate", vendor="Tile", vendor_id=0x0059,
        services=(), rssi_dbm=-58, is_connectable=True,
        first_seen=t_ret, last_seen=t_ret, ad_count=2,
    )
    poller._detect_transitions(t_ret + timedelta(seconds=1))
    seens = poller.drain_transitions()
    assert len(seens) == 1
    assert seens[0].identifier == "STATIC-1"

    # Short 2-byte Find My target must not cluster-merge two distinct unnamed devices
    fm1 = BLEDevice(
        identifier="FM-1", name=None, vendor="Apple, Inc.", vendor_id=0x004C,
        services=(), rssi_dbm=-65, is_connectable=False,
        first_seen=t_ret, last_seen=t_ret, ad_count=1,
        type="Find My target", manufacturer_hex="4c0012020003",
    )
    fm2 = BLEDevice(
        identifier="FM-2", name=None, vendor="Apple, Inc.", vendor_id=0x004C,
        services=(), rssi_dbm=-66, is_connectable=False,
        first_seen=t_ret + timedelta(seconds=5), last_seen=t_ret + timedelta(seconds=5),
        ad_count=1, type="Find My target", manufacturer_hex="4c0012020003",
    )
    poller._create_cluster("FM-1", fm1)
    assert poller._assign_to_cluster(fm2) is None


def test_insight_engine_drops_arrivals_within_network_change_grace():
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    eng = InsightEngine(cluster_min=3, cluster_window_s=120.0)
    eng.observe({"type": "network_change", "ts": t0.isoformat(), "new_router_ip": "10.0.0.1"})
    # 3 new-subnet LAN hosts appear 5..7s after switch (during 30s grace)
    for sec in (5, 6, 7):
        eng.observe({
            "type": "lan_host_seen",
            "ts": (t0 + timedelta(seconds=sec)).isoformat(),
            "familiarity": "first_time",
        })
    # After grace expires at t+40s, those grace-window arrivals MUST NOT fire!
    fired = eng.collect(t0 + timedelta(seconds=40))
    assert not any(ev.code == "new_device_cluster" for ev in fired)


def test_event_logger_redacted_bssid_rotation_meta_and_no_ble_vn_stable_id(tmp_path):
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    log_path = tmp_path / "events.jsonl"
    store = FamiliarityStore(tmp_path / "fam.json")
    logger = EventLogger.to_path(str(log_path), max_bytes=300, max_backups=2)
    logger.set_familiarity_store(store)
    observed: list[dict] = []
    logger.add_observer(observed.append)

    logger.emit_session_meta(scene="office", scene_source="auto", ssid="Corp", now=t0)

    # Associated with BSSID -> transient redacted Connection(bssid=None) -> MUST NOT disassociate!
    c_full = Connection(
        ssid="Corp", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=-50, noise_dbm=-95,
        tx_rate_mbps=300.0, channel=36, channel_width_mhz=80, channel_band="5 GHz",
        phy_mode="802.11ax", security="WPA2 Enterprise", mcs_index=9, nss=2, timestamp=t0,
    )
    c_redacted = Connection(
        ssid=None, bssid=None, rssi_dbm=-52, noise_dbm=-95,
        tx_rate_mbps=300.0, channel=36, channel_width_mhz=80, channel_band="5 GHz",
        phy_mode="802.11ax", security=None, mcs_index=9, nss=2, timestamp=t0 + timedelta(seconds=2),
    )
    logger.emit_connection_update(c_full, now=t0)
    logger.emit_connection_update(c_redacted, now=t0 + timedelta(seconds=2))
    link_states = [e["state"] for e in observed if e.get("type") == "link_state"]
    assert link_states == ["associated"]

    # Coarse ble:vn: model name (e.g. "WH-1000XM5") MUST NOT emit stable_id
    logger.emit_ble_device_seen(BLEDeviceSeenEvent(
        timestamp=t0 + timedelta(seconds=3),
        identifier="hp-1",
        name="WH-1000XM5",
        vendor="Sony",
        rssi_dbm=-60,
        service_categories=(),
        vendor_id=None,
        manufacturer_hex=None,
    ))
    ble_ev = next(e for e in observed if e.get("type") == "ble_device_seen")
    assert "stable_id" not in ble_ev

    # Trigger log rotation and verify rotated file starts with replayed session_meta
    for i in range(5):
        logger.emit_ble_device_seen(BLEDeviceSeenEvent(
            timestamp=t0 + timedelta(seconds=10 + i),
            identifier=f"dev-{i}",
            name=f"Device-{i}",
            vendor="Acme",
            rssi_dbm=-55,
            service_categories=(),
        ))
    logger.close()
    assert (tmp_path / "events.jsonl.1").exists()
    active_lines = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    assert active_lines[0]["type"] == "session_meta"
    assert active_lines[0]["scene"] == "office"


def test_threat_engine_active_ble_and_malformed_type_guards(tmp_path):
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    eng = ThreatEngine(follows_min_locations=2)
    # Non-string device_type must never raise
    eng.observe({"type": "ble_device_seen", "device_type": 123, "identifier": "x", "ts": t0.isoformat()})

    # Continuously carried AirTag observed via observe_active_ble after network_change
    tag = {"type": "ble_device_seen", "identifier": "tag-1", "device_type": "AirTag", "ts": t0.isoformat()}
    eng.observe(tag)
    eng.observe({
        "type": "network_change",
        "ts": (t0 + timedelta(minutes=10)).isoformat(),
        "previous_router_ip": "192.168.1.1",
        "new_router_ip": "10.0.0.1",
        "previous_ssid": "Home",
        "new_ssid": "Office",
    })
    eng.observe_active_ble([tag])
    alerts = eng.collect(t0 + timedelta(minutes=10, seconds=5))
    assert any(a.code == "follows_you" for a in alerts)

    # familiarity_key & oui non-string/non-dict guards
    assert familiarity_key("ble", manufacturer_hex=12345, name=67890) is None  # type: ignore[arg-type]
    bad_oui = tmp_path / "bad.json"
    bad_oui.write_text("[]", encoding="utf-8")
    st = bad_oui.stat()
    assert _load_oui_cached(str(bad_oui.resolve()), st.st_mtime_ns, st.st_size) == {}


def test_latency_wan_ip_change_clears_history_and_familiarity_prunes_corrupt(tmp_path):
    ips = iter(["1.1.1.1", "8.8.8.8"])
    now_clk = [0.0]
    poller = LatencyPoller(
        gateway_ip=" 192.168.1.1 ",
        dns_refresh_s=10.0,
        clock=lambda: now_clk[0],
        dns_resolver=lambda _gw: next(ips),
    )
    assert poller.gateway_ip == "192.168.1.1"
    assert poller._wan_target_ip() == "1.1.1.1"
    poller._history["wan"].append(object())  # type: ignore[arg-type]
    now_clk[0] = 15.0
    assert poller._wan_target_ip() == "8.8.8.8"
    assert len(poller._history["wan"]) == 0

    # FamiliarityStore._prune drops unparseable last_seen instead of pinning as `now`
    fpath = tmp_path / "fam.json"
    fpath.write_text(json.dumps({
        "ble:corrupt": {
            "kind": "ble",
            "first_seen_ever": "not-a-date",
            "last_seen": "not-a-date",
            "total_sightings": 1,
            "days": [],
        }
    }), encoding="utf-8")
    store = FamiliarityStore(fpath)
    store.flush(datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))
    assert len(store) == 0


def test_analyze_source_rank_prefers_auto_over_default_and_layered_ap_vendor():
    events = [
        {"ts": "2026-06-01T12:00:00+00:00", "type": "session_meta", "scene": "home", "scene_source": "default"},
        {"ts": "2026-06-01T12:05:00+00:00", "type": "session_meta", "scene": "office", "scene_source": "auto"},
    ]
    rep = analyze(events)
    assert rep.scene_sources.get("office") == "auto"
    # lookup_ap_vendor works on bundled layered OUI tables without crashing
    assert lookup_ap_vendor("a8:5b:f7:e1:a3:f4") is not None

    # Continuous 8-hour stationary BLE fixture counts as resident, NOT passer-by!
    ble_events = [
        {
            "ts": "2026-06-01T09:00:00+00:00",
            "type": "ble_device_seen",
            "identifier": "ruuvi-1",
            "stable_id": "sid:ble:ruuvi01",
        },
        {
            "ts": "2026-06-01T17:00:00+00:00",
            "type": "ble_device_left",
            "identifier": "ruuvi-1",
            "stable_id": "sid:ble:ruuvi01",
            "seen_for_seconds": 28800.0,
        },
    ] + [
        {
            "ts": f"2026-06-01T{h:02d}:05:00+00:00",
            "type": "ble_device_seen",
            "identifier": f"passer-{h}",
            "stable_id": f"sid:ble:passer{h}",
        }
        for h in range(10, 17)
    ]
    pop = analyze(ble_events).ble_population
    assert pop is not None
    assert pop.residents == 1
    assert pop.passersby == 7
