"""Round 5 regression tests: BLE vendor aliases/FD44, CLI exit codes &
duration validation, analysis malformed-JSONL/anonymize safety, CaptureEngine
teardown, EnvironmentMonitor calibration, FamiliarityStore, and NetworkInventory."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import ble, environment, familiarity, network
from diting.analysis import aggregators, anonymize, report_to_dict, render as render_report
from diting.capture import CaptureEngine
from diting.cli import capture_cmd, companion_cmd, sensors_cmd
from diting.tui import app as tui_app


def test_ble_vendor_aliases_merge_diagnostics_buckets_and_cover_bluetrum():
    now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    devs = [
        ble.BLEDevice(
            identifier="1",
            name=None,
            vendor="Apple Inc.",
            vendor_id=0x004C,
            services=(),
            rssi_dbm=-60,
            is_connectable=False,
            first_seen=now,
            last_seen=now,
            ad_count=1,
        ),
        ble.BLEDevice(
            identifier="2",
            name=None,
            vendor="Apple, Inc.",
            vendor_id=0x004C,
            services=(),
            rssi_dbm=-62,
            is_connectable=False,
            first_seen=now,
            last_seen=now,
            ad_count=1,
        ),
        ble.BLEDevice(
            identifier="3",
            name=None,
            vendor="Bluetrum Technology Co.,Ltd",
            vendor_id=0x0642,
            services=(),
            rssi_dbm=-70,
            is_connectable=False,
            first_seen=now,
            last_seen=now,
            ad_count=1,
        ),
        ble.BLEDevice(
            identifier="4",
            name=None,
            vendor="Samsung Electronics Co., Ltd.",
            vendor_id=0x0075,
            services=(),
            rssi_dbm=-65,
            is_connectable=False,
            first_seen=now,
            last_seen=now,
            ad_count=1,
        ),
    ]
    vendors_line = tui_app._ble_vendors_line(devs).plain
    assert "Apple, Inc. 2" in vendors_line
    assert "Bluetrum 1" in vendors_line
    assert "Samsung 1" in vendors_line
    assert tui_app._ble_event_vendor_label("Bluetrum Technology Co.,Ltd", None, None, None, ()) == "Bluetrum"
    assert tui_app._ble_event_vendor_label("Samsung Electronics Co., Ltd.", None, None, None, ()) == "Samsung"


def test_ble_detect_advertisement_recognizes_fd44_find_my():
    assert ble._SERVICE_CATEGORY["FD44"] == "Find My"
    dev_type, _ = ble.detect_advertisement({"service_uuids": ["FD44"]})
    assert dev_type == "Find My target"


def test_cli_keyboard_interrupt_exits_130(monkeypatch):
    cli_main_mod = importlib.import_module("diting.cli.main")

    def raise_kb(*_a, **_kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(sensors_cmd, "_run_scan", raise_kb)
    with pytest.raises(KeyboardInterrupt):
        cli_main_mod._dispatch_scan([], None)

    monkeypatch.setattr(sensors_cmd, "_run_calibrate", raise_kb)
    with pytest.raises(SystemExit) as exc_info:
        cli_main_mod._dispatch_calibrate([], None)
    assert exc_info.value.code == 130


def test_cli_non_positive_duration_and_companion_args_exit_2(capsys):
    with pytest.raises(SystemExit) as e1:
        asyncio.run(sensors_cmd._run_scan(["--duration", "0", "--json"]))
    assert e1.value.code == 2
    assert json.loads(capsys.readouterr().err)["error"]

    with pytest.raises(SystemExit) as e2:
        asyncio.run(sensors_cmd._run_calibrate(["--duration", "-5"]))
    assert e2.value.code == 2
    assert "positive" in capsys.readouterr().err or "正整数" in capsys.readouterr().err

    with pytest.raises(SystemExit) as e3:
        companion_cmd._run_companion(["bogus", "--json"])
    assert e3.value.code == 2
    assert json.loads(capsys.readouterr().err)["error"]


def test_analysis_aggregators_survive_malformed_jsonl_nan_and_unhashables():
    events = [
        {
            "ts": "2026-12-11T12:00:00+08:00",
            "type": "session_meta",
            "monitors": {"wifi": {"active": True}},
            "permissions": "not-a-dict",
            "scene": "home",
            "scene_source": ["bad"],
        },
        {
            "ts": "2026-12-11T12:00:01+08:00",
            "type": "link_state",
            "state": "associated",
            "ssid": ["list-ssid"],
            "bssid": {"bad": 1},
            "quality": {"rssi_dbm": float("nan"), "snr_db": float("inf")},
        },
        {
            "ts": "2026-12-11T12:00:02+08:00",
            "type": "rf_stir",
            "mode": ["bad"],
            "confidence": {"bad": 1},
            "location": [1, 2],
            "bssid": ["bad"],
            "magnitude_db": float("nan"),
        },
        {
            "ts": "2026-12-11T12:00:03+08:00",
            "type": "ble_device_left",
            "seen_for_seconds": float("inf"),
        },
        {
            "ts": "2026-12-11T12:00:04+08:00",
            "type": "latency_spike",
            "target": ["bad"],
            "rtt_ms": True,
        },
        {
            "ts": "2026-12-11T12:00:05+08:00",
            "type": "lan_host_dhcp_rotation",
            "mac": ["bad"],
            "vendor": 123,
        },
    ]
    report = aggregators.analyze(
        events,
        source_path="/Users/alice/secret/run.jsonl",
        source_paths=["/Users/alice/secret/run.jsonl"],
    )
    assert report.total_events == len(events)
    assert report.latency_spike_max_rtt is None
    assert report.ble_dwell is None

    # --anonymize must redact source paths and scrub service_data_id / manufacturer_hex.
    anon = anonymize.Anonymizer()
    d = report_to_dict(report, anonymizer=anon)
    assert "/Users/alice" not in json.dumps(d)
    assert d["source_paths"] == ["FILE_1"]
    rendered = render_report(report, anonymizer=anon)
    assert "/Users/alice" not in rendered
    scrubbed = anonymize.scrub_event(
        {
            "type": "ble_device_seen",
            "identifier": "abc",
            "service_data_id": "mibeacon:aa:bb:cc:dd:ee:ff",
            "manufacturer_hex": "4c00100511223344",
        },
        anon,
    )
    assert "aa:bb:cc:dd:ee:ff" not in json.dumps(scrubbed)
    assert "4c00100511223344" not in json.dumps(scrubbed)


def test_environment_calibration_allows_zero_stddev_and_writes_0600(tmp_path: Path):
    cal_path = tmp_path / "diting-baseline.json"
    environment.write_calibration({"AA:BB:CC:DD:EE:01": [-55, -55, -55]}, path=cal_path)
    mode = stat.S_IMODE(os.stat(cal_path).st_mode)
    assert mode == 0o600

    loaded = environment.load_calibration(cal_path)
    assert loaded["aa:bb:cc:dd:ee:01"]["rssi_stddev"] == 0.0

    mon = environment.EnvironmentMonitor(
        inventory=network.NetworkInventory(),
        calibration=loaded,
    )
    now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    state = {"history": []}
    assert mon._baseline_sigma("aa:bb:cc:dd:ee:01", state, now) == 0.0


def test_familiarity_and_network_inventory_edge_cases(tmp_path: Path):
    assert familiarity.familiarity_key("ap", bssid="AA:BB:CC:DD:EE:FF") == "ap:aa:bb:cc:dd:ee:ff"

    store_path = tmp_path / "fam.json"
    store_path.write_text(
        json.dumps({
            "corrupt_non_dict": 12345,
            "ap:aa:bb:cc:dd:ee:ff": {
                "kind": "ap",
                "first_seen_ever": "0001-01-01T00:00:00",
                "last_seen": "2026-12-11T12:00:00+08:00",
                "total_sightings": 1,
                "days": "2026-12-11",  # corrupt string must not split into 10 chars!
                "dwell_ewma_s": float("nan"),
            },
        }),
        encoding="utf-8",
    )
    store = familiarity.FamiliarityStore(store_path)
    rec = store._records["ap:aa:bb:cc:dd:ee:ff"]
    assert rec.days == set()
    assert rec.dwell_ewma_s is None
    store.observe_left("ap:aa:bb:cc:dd:ee:ff", float("nan"))
    assert rec.dwell_ewma_s is None

    inv = network.NetworkInventory(
        aps=(network.APEntry(name="AP-1", mgmt_mac="bad-mac"),),
    )
    assert inv._closest_in_window(-1, predicate=lambda _ap: True) is None
    assert inv._closest_in_window(5, predicate=lambda _ap: True) is None


def test_capture_engine_runs_teardown_when_setup_raises(monkeypatch):
    teardown_called = {"n": 0}
    engine = CaptureEngine(
        backend=SimpleNamespace(),
        inv=network.NetworkInventory(),
        logger=SimpleNamespace(close=lambda: None),
        sensors=set(),
    )

    def boom():
        raise RuntimeError("setup failure")

    async def fake_teardown():
        teardown_called["n"] += 1

    monkeypatch.setattr(engine, "_setup", boom)
    monkeypatch.setattr(engine, "_teardown", fake_teardown)
    with pytest.raises(RuntimeError, match="setup failure"):
        asyncio.run(engine.run(duration_s=0.01))
    assert teardown_called["n"] == 1


def test_capture_tail_keyboard_interrupt_exits_130(monkeypatch, tmp_path: Path):
    f = tmp_path / "run.jsonl"
    f.write_text('{"type":"note"}\n', encoding="utf-8")

    class FakeStore:
        def read_record(self, _name: str):
            return {"capture_path": str(f)}

    def fake_sleep(_s):
        raise KeyboardInterrupt

    monkeypatch.setattr(capture_cmd.time, "sleep", fake_sleep)
    with pytest.raises(SystemExit) as exc_info:
        capture_cmd._follow_capture(FakeStore(), "demo")
    assert exc_info.value.code == 130
