"""Tests for Phase 4D: privacy-safe offline stable_id, replay, and troubleshoot."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import pytest

from diting import cli
from diting.analysis import (
    Anonymizer,
    aggregate_ble_population,
    parse_jsonl,
    scrub_event,
)
from diting.companion.protocol.events_schema import LOCAL_ONLY_FIELDS
from diting.event_log import EventLogger
from diting.events import BLEDeviceSeenEvent, LANHostSeenEvent
from diting.familiarity import FamiliarityStore, stable_id_for_key
from diting.models import Connection


def test_stable_id_hmac_is_salted_deterministic_and_local_only(tmp_path):
    store = FamiliarityStore(tmp_path / "fam.json")
    sid1 = store.stable_id_for("ble:0157a1b2c3d4")
    sid2 = store.stable_id_for("ble:0157a1b2c3d4")
    sid_other = store.stable_id_for("ble:0157deadbeef")

    assert sid1 is not None
    assert sid1.startswith("sid:ble:")
    assert sid1 == sid2
    assert sid1 != sid_other
    # Raw payload must never leak into the opaque stable_id.
    assert "0157a1b2c3d4" not in sid1

    # Different salt yields a different HMAC for the same key.
    alt = stable_id_for_key("ble:0157a1b2c3d4", salt=b"\x01" * 32)
    assert alt != sid1

    # Salt file is persisted privately (0600) next to the store.
    salt_file = tmp_path / "diting-salt"
    assert salt_file.is_file()
    assert (os.stat(salt_file).st_mode & 0o777) == 0o600

    # Local-only: stripped before companion wire.
    assert "stable_id" in LOCAL_ONLY_FIELDS


def test_event_log_stamps_stable_id_and_analyzer_prefers_it(tmp_path):
    log_path = tmp_path / "events.jsonl"
    store = FamiliarityStore(tmp_path / "fam.json")
    logger = EventLogger.to_path(str(log_path))
    logger.set_familiarity_store(store)

    # Same physical BLE device (manufacturer_hex) under two rotating UUIDs,
    # with no name and no vendor (so pre-stable_id offline logs couldn't link them).
    for idx, rot in enumerate(("ROT-1", "ROT-2")):
        logger.emit_ble_device_seen(BLEDeviceSeenEvent(
            timestamp=datetime(2026, 6, 1, 9 + idx, 0, tzinfo=timezone.utc),
            identifier=rot,
            name=None,
            vendor=None,
            rssi_dbm=-62,
            service_categories=(),
            vendor_id=0x0157,
            manufacturer_hex="0157aabbccdd",
        ))
    logger.emit_lan_host_seen(LANHostSeenEvent(
        timestamp=datetime(2026, 6, 1, 9, 5, tzinfo=timezone.utc),
        mac="AA:BB:CC:DD:EE:FF",
        ip="192.168.1.42",
        vendor="Apple, Inc.",
        hostname=None,
        bonjour_name=None,
        is_randomised_mac=False,
    ))
    logger.close()

    rows = parse_jsonl(log_path)
    ble_rows = [r for r in rows if r["type"] == "ble_device_seen"]
    assert len(ble_rows) == 2
    assert ble_rows[0]["stable_id"] == ble_rows[1]["stable_id"]
    assert ble_rows[0]["stable_id"].startswith("sid:ble:")
    assert "0157aabbccdd" not in json.dumps(ble_rows[0])

    lan_row = next(r for r in rows if r["type"] == "lan_host_seen")
    assert lan_row["stable_id"].startswith("sid:lan:")

    # Offline analyzer links both rotating anonymous sightings into 1 physical device!
    pop = aggregate_ble_population(rows)
    assert pop is not None
    assert pop.distinct_devices == 1
    assert pop.unkeyable_sightings == 0


def test_anonymizer_scrubs_stable_id():
    anon = Anonymizer()
    ev = {
        "type": "ble_device_seen",
        "ts": "2026-06-01T09:00:00+00:00",
        "identifier": "ROT-1",
        "stable_id": "sid:ble:0123456789abcdef",
    }
    scrubbed = scrub_event(ev, anon)
    assert scrubbed["stable_id"] != ev["stable_id"]
    assert scrubbed["stable_id"].startswith("BLE_")


def test_replay_filters_sorts_and_limits_jsonl(tmp_path, capsys):
    log = tmp_path / "cap.jsonl"
    # Intentionally out of order across TZ offsets.
    lines = [
        {"ts": "2026-06-01T10:05:00+00:00", "type": "loss_burst", "target": "wan", "loss_pct": 40},
        {"ts": "2026-06-01T18:01:00+08:00", "type": "roam", "kind": "inter_ap", "previous_bssid": "aa", "new_bssid": "bb"},
        {"ts": "2026-06-01T10:03:00+00:00", "type": "ble_device_seen", "identifier": "u1", "name": "Tag"},
        {"ts": "2026-06-01T10:06:00+00:00", "type": "roam", "kind": "band_switch", "previous_bssid": "bb", "new_bssid": "cc"},
    ]
    log.write_text("\n".join(json.dumps(x) for x in lines) + "\n")

    cli._run_replay([str(log), "--type", "roam,loss_burst", "--limit", "2", "--json"])
    out_lines = [json.loads(ln) for ln in capsys.readouterr().out.strip().splitlines()]
    assert [o["type"] for o in out_lines] == ["roam", "loss_burst"]
    assert out_lines[0]["new_bssid"] == "bb"


def test_replay_human_timeline_output(tmp_path, capsys):
    log = tmp_path / "cap.jsonl"
    log.write_text(
        json.dumps({"ts": "2026-06-01T10:00:00+00:00", "type": "latency_spike", "target": "router", "rtt_ms": 140}) + "\n"
    )
    cli._run_replay([str(log), "--no-delay"])
    out = capsys.readouterr().out
    assert "10:00:00" in out
    assert "[latency_spike]" in out
    assert "140ms" in out


def test_troubleshoot_zoom_log_detects_loss_and_jitter(tmp_path, capsys):
    log = tmp_path / "zoom.jsonl"
    rows = [
        {"ts": "2026-06-01T10:00:00+00:00", "type": "link_state", "state": "associated", "ssid": "Home", "bssid": "aa:bb:cc:dd:ee:01", "quality": {"rssi_dbm": -76, "noise_dbm": -92, "snr_db": 16, "channel_band": "5 GHz"}},
        {"ts": "2026-06-01T10:01:00+00:00", "type": "latency_spike", "target": "router", "rtt_ms": 180},
        {"ts": "2026-06-01T10:01:10+00:00", "type": "latency_spike", "target": "router", "rtt_ms": 220},
        {"ts": "2026-06-01T10:01:20+00:00", "type": "latency_spike", "target": "wan", "rtt_ms": 260},
        {"ts": "2026-06-01T10:02:00+00:00", "type": "loss_burst", "target": "router", "loss_pct": 30},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    cli._run_troubleshoot(["zoom", "--log", str(log), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["scenario"] == "zoom"
    assert doc["source"] == "log"
    assert doc["verdict"] == "critical"
    by_name = {c["name"]: c["status"] for c in doc["checks"]}
    assert by_name["packet_loss"] == "critical"
    assert by_name["latency_jitter"] == "warn"
    assert by_name["snr"] == "warn"
    assert len(doc["recommendations"]) >= 3


def test_troubleshoot_slow_live_detects_weak_phy_and_snr(monkeypatch, capsys):
    weak_conn = Connection(
        timestamp=datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc),
        ssid="Cafe",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-78,
        noise_dbm=-92,
        tx_rate_mbps=54.0,
        channel=6,
        channel_width_mhz=20,
        channel_band="2.4 GHz",
        phy_mode="802.11n",
        security="WPA2",
        mcs_index=3,
        nss=1,
    )

    class _FakeBackend:
        def get_connection(self):
            return weak_conn

    monkeypatch.setattr(cli, "MacOSWiFiBackend", _FakeBackend)
    cli._run_troubleshoot(["slow", "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["scenario"] == "slow"
    assert doc["source"] == "live"
    assert doc["verdict"] == "critical"
    by_name = {c["name"]: c["status"] for c in doc["checks"]}
    assert by_name["rssi"] == "critical"
    assert by_name["snr"] == "critical"
    assert by_name["band"] == "warn"
    assert by_name["tx_rate"] == "warn"
    assert by_name["phy_mode"] == "warn"


def test_troubleshoot_roam_log_detects_sticky_and_drops(tmp_path, capsys):
    log = tmp_path / "roam.jsonl"
    rows = [
        {"ts": "2026-06-01T10:00:00+00:00", "type": "link_state", "state": "associated", "ssid": "Office", "bssid": "aa:01", "quality": {"rssi_dbm": -82}},
        {"ts": "2026-06-01T10:01:00+00:00", "type": "link_state", "state": "disassociated"},
        {"ts": "2026-06-01T10:02:00+00:00", "type": "link_state", "state": "disassociated"},
    ]
    for i in range(6):
        rows.append({"ts": f"2026-06-01T10:0{3 + i}:00+00:00", "type": "roam", "kind": "band_switch"})
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    cli._run_troubleshoot(["roam", "--log", str(log), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["verdict"] == "critical"
    by_name = {c["name"]: c["status"] for c in doc["checks"]}
    assert by_name["disassociations"] == "critical"
    assert by_name["band_ping_pong"] == "warn"
    assert by_name["sticky_rssi_floor"] == "warn"


def test_troubleshoot_unknown_scenario_exits_2(capsys):
    with pytest.raises(SystemExit) as exc:
        cli._run_troubleshoot(["bogus"])
    assert exc.value.code == 2
    assert "bogus" in capsys.readouterr().err
