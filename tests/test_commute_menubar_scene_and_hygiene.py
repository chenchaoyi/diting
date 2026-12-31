"""Regression & class-wide guard tests for real-world commute disassociation,
Menu Bar login LaunchAgent auto-start, dynamic scene re-evaluation, familiarity
hygiene, daemon log copy-truncate rotation, and non-blocking companion control."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import plistlib
from pathlib import Path
import stat
import threading
import time
from typing import Any

import pytest

from diting import _dynamic_store, daemon, i18n, macos_backend, scene
from diting.capture import CaptureEngine
from diting.cli import args as cli_args
from diting.companion import runtime as cruntime
from diting.event_log import EventLogger
from diting.familiarity import FamiliarityStore, familiarity_key
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.outage_log import OutageRecord, OutageStore, OutageTracker
from diting.weekly_report import build_weekly_report


def _utc(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 31, hour, minute, second, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 1. CoreWLAN idle AWDL channel vs TCC-redacted live association
# ---------------------------------------------------------------------------


def test_macos_backend_idle_awdl_channel_returns_none_while_tcc_redacted_stays_associated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cls = macos_backend.MacOSWiFiBackend
    b = cls.__new__(cls)
    b._last_tx_rate_mbps = None
    b._last_tx_rate_key = (None, None)
    b._helper_path = None
    b._helper_iface_meta = {}
    b._helper_conn_probe_ts = 0.0

    class _Chan:
        def channelNumber(self) -> int:
            return 149

        def channelWidth(self) -> int:
            return 3

        def channelBand(self) -> int:
            return 2

    class _IdleAwdlIface:
        def powerOn(self) -> bool:
            return True

        def wlanChannel(self):
            return _Chan()

        def ssid(self):
            return None

        def bssid(self):
            return None

        def interfaceName(self) -> str:
            return "en0"

        def rssiValue(self) -> int:
            return 0

        def noiseMeasurement(self) -> int:
            return 0

        def transmitRate(self) -> float:
            return 0.0

        def activePHYMode(self) -> int:
            return 0  # CWPHYModeNone

        def security(self) -> int:
            return 0

        def countryCode(self):
            return None

        def hardwareAddress(self) -> str:
            return "11:22:33:44:55:66"

    monkeypatch.setattr(b, "_interface", lambda: _IdleAwdlIface())
    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _i: _dynamic_store.CachedAssociation(bssid=None, ssid=None, channel=None),
    )
    monkeypatch.setattr(macos_backend, "_get_ipv4_and_router", lambda _i: (None, None))
    assert b.get_connection() is None

    # TCC-redacted associated link: SSID & BSSID redacted, yet live RSSI / PHY exist.
    class _RedactedAssociatedIface(_IdleAwdlIface):
        def rssiValue(self) -> int:
            return -54

        def activePHYMode(self) -> int:
            return 6  # 802.11ax

    monkeypatch.setattr(b, "_interface", lambda: _RedactedAssociatedIface())
    conn = b.get_connection()
    assert conn is not None
    assert conn.ssid is None
    assert conn.rssi_dbm == -54
    assert conn.phy_mode == "802.11ax"

    # Powered-off Wi-Fi radio returns None even if CoreWLAN returns a stale channel object.
    class _PoweredOffIface(_RedactedAssociatedIface):
        def powerOn(self) -> bool:
            return False

    monkeypatch.setattr(b, "_interface", lambda: _PoweredOffIface())
    assert b.get_connection() is None
    assert b.permission_state() == "unknown"


# ---------------------------------------------------------------------------
# 2. 45-Minute Commute Outage Fence, Unprobed Gap Clamp & Weekly Healing
# ---------------------------------------------------------------------------


def test_outage_tracker_fences_network_change_clamps_unprobed_gap_and_preserves_co_outage(
    tmp_path: Path,
) -> None:
    mono = [100.0]
    wall = [_utc(10, 43, 18).timestamp()]
    store = OutageStore(tmp_path / "outages.jsonl")
    tracker = OutageTracker(
        store,
        loss_threshold=3,
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )

    # 1) Office gateway drops 4 pings while driving out of range.
    for sec in range(4):
        ts = _utc(10, 43, 22 + sec)
        mono[0] += 1.0
        wall[0] = ts.timestamp()
        tracker.observe_sample(
            target="router",
            lost=True,
            ts=ts,
            target_ip="11.10.128.1",
            ssid="OfficeCorp",
            gateway_ip="11.10.128.1",
        )
    assert "router" in tracker.active_targets

    # Network changes on arrival home -> open office streak is discarded, NOT
    # closed as a 2706s router outage when home gateway 192.168.124.1 replies!
    arrive_ts = _utc(11, 28, 31)
    mono[0] += 20.0
    wall[0] = arrive_ts.timestamp()
    tracker.observe_network_change(
        ts=arrive_ts,
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    closed = tracker.observe_sample(
        target="router",
        lost=False,
        ts=arrive_ts,
        target_ip="192.168.124.1",
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    assert closed is None
    assert tracker.session_records == []

    # 2) Even if `observe_network_change` were bypassed, differing `gateway_ip`
    # or an unprobed DarkWake gap (>15s) never stretches duration to 45 minutes.
    next_base_ts = arrive_ts + timedelta(seconds=15)
    mono[0] += 15.0
    wall[0] = next_base_ts.timestamp()
    for sec in range(4):
        ts = next_base_ts + timedelta(seconds=sec)
        mono[0] += 1.0
        wall[0] = ts.timestamp()
        tracker.observe_sample(
            target="router",
            lost=True,
            ts=ts,
            target_ip="192.168.124.1",
            ssid="Home5G",
            gateway_ip="192.168.124.1",
        )
    # 18s unprobed router gap while another probe tick kept process clocks warm
    # (dt_mono <= 20s SUSPEND_SAMPLE_GAP_S, yet router gap > 15s UNPROBED_GAP_MAX_S).
    mono[0] += 10.0
    mid_ts = next_base_ts + timedelta(seconds=13)
    wall[0] = mid_ts.timestamp()
    tracker.observe_sample(
        target="wan",
        lost=True,
        ts=mid_ts,
        target_ip="8.8.8.8",
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    mono[0] += 8.0
    resume_ts = next_base_ts + timedelta(seconds=21)
    wall[0] = resume_ts.timestamp()
    clamped = tracker.observe_sample(
        target="router",
        lost=False,
        ts=resume_ts,
        target_ip="192.168.124.1",
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    assert clamped is not None
    assert clamped.duration_s <= 4.0
    tracker._consec_losses.clear()
    tracker._first_loss_ts.clear()

    # 3) Co-started router + WAN outage is preserved when WAN recovers while
    # router still drops ICMP (not erased on the 2nd healthy WAN tick).
    co_base_ts = resume_ts + timedelta(seconds=5)
    mono[0] += 5.0
    wall[0] = co_base_ts.timestamp()
    for sec in range(3):
        ts = co_base_ts + timedelta(seconds=sec)
        mono[0] += 1.0
        wall[0] = ts.timestamp()
        tracker.observe_sample(
            target="wan",
            lost=True,
            ts=ts,
            target_ip="8.8.8.8",
            ssid="Home5G",
            gateway_ip="192.168.124.1",
        )
        tracker.observe_sample(
            target="router",
            lost=True,
            ts=ts,
            target_ip="192.168.124.1",
            ssid="Home5G",
            gateway_ip="192.168.124.1",
        )
    assert set(tracker.active_targets) == {"router", "wan"}
    rec_ts_1 = co_base_ts + timedelta(seconds=5)
    mono[0] += 3.0
    wall[0] = rec_ts_1.timestamp()
    wan_rec = tracker.observe_sample(
        target="wan",
        lost=False,
        ts=rec_ts_1,
        target_ip="8.8.8.8",
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    assert wan_rec is not None and wan_rec.target == "wan"
    rec_ts_2 = co_base_ts + timedelta(seconds=6)
    mono[0] += 1.0
    wall[0] = rec_ts_2.timestamp()
    tracker.observe_sample(
        target="wan",
        lost=False,
        ts=rec_ts_2,
        target_ip="8.8.8.8",
        ssid="Home5G",
        gateway_ip="192.168.124.1",
    )
    router_recs = [r for r in tracker.session_records if r.target == "router"]
    assert len(router_recs) == 2
    assert router_recs[-1].duration_s == pytest.approx(6.0, abs=0.5)


def test_weekly_report_heals_45min_isolated_commute_router_outage_and_90_bursts(
    tmp_path: Path,
) -> None:
    outage_file = tmp_path / "outages.jsonl"
    store = OutageStore(outage_file)
    # Exact reproduction of the live 2706.12s commute router artifact + 90 bursts
    # with zero WAN or Wi-Fi outages.
    start_dt = _utc(10, 43, 25)
    end_dt = _utc(11, 28, 31)
    store.append(
        OutageRecord(
            started_at=start_dt.isoformat(),
            ended_at=end_dt.isoformat(),
            duration_s=2706.12,
            target="router",
            cause="loss_burst",
            peak_loss_pct=100.0,
            ssid="OfficeCorp",
            gateway_ip="11.10.128.1",
            target_ip="11.10.128.1",
        )
    )
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    events_path = logs_dir / "daemon-events.jsonl"
    lines = [
        json.dumps({"ts": (_utc(8, 0, 0)).isoformat(), "type": "session_meta"})
    ]
    for i in range(90):
        t_ev = start_dt + timedelta(seconds=i * 30)
        lines.append(
            json.dumps(
                {
                    "ts": t_ev.isoformat(),
                    "type": "loss_burst",
                    "target": "router",
                    "target_ip": "11.10.128.1",
                    "loss_pct": 100.0,
                    "lost_in_window": 5,
                }
            )
        )
    events_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    rep = build_weekly_report(
        days=7.0,
        now=_utc(14, 20, 0),
        outage_store=store,
        familiarity_path=tmp_path / "empty-fam.json",
        logs_dirs=[logs_dir],
    )
    assert rep["outage_count"] == 0
    assert rep["telemetry"]["loss_bursts"] == 0
    assert rep["score"] >= 95
    assert rep["grade"] == "A"

    # Real 60s home-router crash (between 30s and 300s) MUST still be counted!
    store.append(
        OutageRecord(
            started_at=_utc(13, 10, 0).isoformat(),
            ended_at=_utc(13, 11, 0).isoformat(),
            duration_s=60.0,
            target="router",
            cause="loss_burst",
            peak_loss_pct=100.0,
            ssid="Home5G",
            gateway_ip="192.168.124.1",
            target_ip="192.168.124.1",
        )
    )
    rep_real = build_weekly_report(
        days=7.0,
        now=_utc(14, 20, 0),
        outage_store=store,
        familiarity_path=tmp_path / "empty-fam.json",
        logs_dirs=[logs_dir],
    )
    assert rep_real["outage_count"] == 1
    assert rep_real["attribution"]["router"]["count"] == 1


# ---------------------------------------------------------------------------
# 3. Companion Menu Bar LaunchAgent + Safe Interactive Uninstall
# ---------------------------------------------------------------------------


def test_install_and_uninstall_launch_agent_manage_companion_menubar_plist_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agents_dir = tmp_path / "LaunchAgents"
    state_root = tmp_path / "state"
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))

    launchctl_calls: list[list[str]] = []

    def _fake_launchctl(args: list[str]) -> tuple[int, str]:
        launchctl_calls.append(list(args))
        return 0, ""

    monkeypatch.setattr(daemon, "_run_launchctl", _fake_launchctl)
    monkeypatch.setattr(daemon, "is_daemon_running", lambda *_a, **_kw: (True, {"pid": 4242}))

    res = daemon.install_launch_agent(root=state_root, load_with_launchctl=True)
    assert res["installed"] is True
    daemon_plist = agents_dir / "dev.ccy.diting.daemon.plist"
    menubar_plist = agents_dir / "dev.ccy.diting.menubar.plist"
    assert daemon_plist.is_file()
    assert menubar_plist.is_file()

    mb_doc = plistlib.loads(menubar_plist.read_bytes())
    assert mb_doc["Label"] == "dev.ccy.diting.menubar"
    assert mb_doc["RunAtLoad"] is True
    assert mb_doc["KeepAlive"] is False
    assert mb_doc["LimitLoadToSessionType"] == "Aqua"
    assert mb_doc["ProgramArguments"][-1] == "--menubar"

    # Pre-created log files have strict 0600 permissions.
    for log_name in ("daemon.out.log", "daemon.err.log"):
        lp = state_root / "logs" / log_name
        assert lp.is_file()
        assert stat.S_IMODE(lp.stat().st_mode) == 0o600

    # Interactive toggle-off (`stop_menubar=False`) removes both plists WITHOUT
    # running `bootout .../dev.ccy.diting.menubar` (never kills live Menu Bar UI).
    launchctl_calls.clear()
    unres = daemon.uninstall_launch_agent(root=state_root, unload_with_launchctl=True)
    assert unres["uninstalled"] is True
    assert not daemon_plist.exists()
    assert not menubar_plist.exists()
    assert not any("dev.ccy.diting.menubar" in " ".join(c) for c in launchctl_calls)

    # Full package teardown (`stop_menubar=True`) DOES bootout `dev.ccy.diting.menubar`.
    daemon.install_launch_agent(root=state_root, load_with_launchctl=False)
    launchctl_calls.clear()
    daemon.uninstall_launch_agent(
        root=state_root,
        unload_with_launchctl=True,
        stop_menubar=True,
    )
    assert any("dev.ccy.diting.menubar" in " ".join(c) for c in launchctl_calls)


# ---------------------------------------------------------------------------
# 4. Dynamic Unpinned Scene Re-Evaluation (`office` -> `home`)
# ---------------------------------------------------------------------------


def test_dynamic_scene_reevaluates_across_enterprise_office_to_home_commute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DITING_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("DITING_OUTAGE_LOG", str(tmp_path / "outages.jsonl"))
    monkeypatch.setenv("DITING_FAMILIARITY_STORE", str(tmp_path / "fam.json"))
    monkeypatch.delenv("DITING_SCENE", raising=False)

    office_conn = Connection(
        ssid="CorpEnterprise",
        bssid="aa:bb:cc:00:00:01",
        rssi_dbm=-55,
        noise_dbm=-92,
        tx_rate_mbps=600.0,
        tx_rate_idle=False,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Enterprise",
        mcs_index=9,
        nss=2,
        timestamp=_utc(9, 0, 0),
        ip_address="11.10.160.20",
        router_ip="11.10.128.1",
    )
    home_conn = Connection(
        ssid="HomePersonal5G",
        bssid="40:fe:95:00:00:02",
        rssi_dbm=-48,
        noise_dbm=-94,
        tx_rate_mbps=866.0,
        tx_rate_idle=False,
        channel=149,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Personal",
        mcs_index=11,
        nss=2,
        timestamp=_utc(11, 30, 0),
        ip_address="192.168.124.8",
        router_ip="192.168.124.1",
    )

    class _FakeBackend:
        def __init__(self) -> None:
            self.conn: Connection | None = office_conn

        def get_connection(self) -> Connection | None:
            return self.conn

        def scan(self) -> list[ScanResult]:
            return []

    fb = _FakeBackend()
    scene.set_scene("office")
    status_changes: list[str] = []
    engine = CaptureEngine(
        fb,
        NetworkInventory(),
        logger=EventLogger(None),
        sensors={"wifi"},
        scene_source=scene.SOURCE_AUTO,
        on_status_change=lambda: status_changes.append(scene.get_scene()),
    )
    engine._latest_connection = office_conn
    assert engine.snapshot_status()["scene"] == "office"

    # Commute home: SSID + security + gateway switch to personal home Wi-Fi.
    engine._latest_connection = home_conn
    changed = engine._maybe_refresh_dynamic_scene(same_network=False)
    assert changed is True
    assert scene.get_scene() == "home"
    assert engine.snapshot_status()["scene"] == "home"
    assert engine._ble_presence_gate_s == 5.0

    # Hysteresis on same non-enterprise SSID: 32 BSSIDs -> office; 24 BSSIDs stays office; 12 -> home.
    engine._latest_visible_bssid_count = 32
    assert engine._maybe_refresh_dynamic_scene(same_network=True) is True
    assert scene.get_scene() == "office"
    engine._latest_visible_bssid_count = 24
    assert engine._maybe_refresh_dynamic_scene(same_network=True) is False
    assert scene.get_scene() == "office"
    engine._latest_visible_bssid_count = 12
    assert engine._maybe_refresh_dynamic_scene(same_network=True) is True
    assert scene.get_scene() == "home"

    # Explicit CLI `--scene office` NEVER auto-mutates across networks.
    scene.set_scene("office")
    pinned_engine = CaptureEngine(
        fb,
        NetworkInventory(),
        logger=EventLogger(None),
        sensors={"wifi"},
        scene_source=scene.SOURCE_CLI,
    )
    pinned_engine._latest_connection = home_conn
    assert pinned_engine._maybe_refresh_dynamic_scene(same_network=False) is False
    assert scene.get_scene() == "office"
    scene.set_scene("home")
    _ = cli_args


# ---------------------------------------------------------------------------
# 5. Familiarity Hygiene: Rotating BLE Exclusions, Self-Healing Purge,
#    Per-Kind BLE Quota, Dirty-Gated Flush, Private-MAC & Scene-Scoped LAN
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("vendor_id", "mfg_hex", "vendor"),
    [
        (0x011B, "1b010203040506070809", "Hewlett Packard Enterprise"),
        (0x038F, "8f031020304050607080", "Xiaomi Inc."),
        (0x027D, "7d020500000000000000", "HUAWEI Technologies Co., Ltd."),
        (0x09C6, "c609a1b2c3d4e5f60718", "HONOR Device Co., Ltd."),
        (0x079A, "9a071122334455667788", "Guangdong OPPO Mobile"),
        (0x00E0, "e0001122334455667788", "Google"),
        (0xFFFF, "ffffdeadbeef01020304", "Reserved"),
        (0x0499, "99040500000000000000", "Ruuvi Innovations Ltd."),  # sparse zero body
    ],
)
def test_familiarity_key_excludes_rotating_telemetry_and_sparse_zero_ble_payloads(
    vendor_id: int,
    mfg_hex: str,
    vendor: str,
) -> None:
    k = familiarity_key(
        "ble",
        manufacturer_hex=mfg_hex,
        vendor_id=vendor_id,
        vendor=vendor,
    )
    assert k == f"ble:vg:{vendor}"


def test_familiarity_store_self_heals_legacy_hex_enforces_ble_quota_and_dirty_flush(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "fam.json"
    now = _utc(12, 0, 0)
    ts = now.isoformat()
    day = now.date().isoformat()

    raw_doc: dict[str, Any] = {
        "lan:aa:bb:cc:dd:ee:01": {
            "kind": "lan",
            "first_seen_ever": ts,
            "last_seen": ts,
            "total_sightings": 5,
            "days": [day],
        },
        "ap:11:22:33:44:55:66": {
            "kind": "ap",
            "first_seen_ever": ts,
            "last_seen": ts,
            "total_sightings": 10,
            "days": [day],
        },
    }
    # Inject 100 legacy Microsoft 0600 + 100 Aruba 1b01 + 1,350 synthetic BLE records.
    for i in range(100):
        raw_doc[f"ble:060001092022{i:08x}"] = {
            "kind": "ble",
            "first_seen_ever": ts,
            "last_seen": ts,
            "total_sightings": 1,
            "days": [day],
        }
        raw_doc[f"ble:1b01deadbeef{i:08x}"] = {
            "kind": "ble",
            "first_seen_ever": ts,
            "last_seen": ts,
            "total_sightings": 1,
            "days": [day],
        }
    for i in range(1350):
        raw_doc[f"ble:vn:999/Device-{i:04d}"] = {
            "kind": "ble",
            "first_seen_ever": ts,
            "last_seen": ts,
            "total_sightings": 3,
            "days": [day],
        }
    store_path.write_text(json.dumps(raw_doc), encoding="utf-8")

    s = FamiliarityStore(store_path)
    # Legacy 0600 and 1b01 keys purged immediately on load!
    assert s.record("ble:06000109202200000001") is None
    assert s.record("ble:1b01deadbeef00000001") is None
    s.flush()

    lock_path = tmp_path / "fam.json.lock"
    assert lock_path.is_file()
    assert stat.S_IMODE(lock_path.stat().st_mode) == 0o600

    # LAN and AP baselines MUST survive even when BLE exceeds _MAX_BLE_ENTITIES (1200).
    assert s.record("lan:aa:bb:cc:dd:ee:01") is not None
    assert s.record("ap:11:22:33:44:55:66") is not None
    assert len(s) <= 1202

    # Clean second flush performs zero disk rewrite (`st_mtime_ns` unchanged).
    mtime_1 = store_path.stat().st_mtime_ns
    time.sleep(0.02)
    s.flush()
    assert store_path.stat().st_mtime_ns == mtime_1


def test_weekly_report_scopes_home_unconfirmed_lan_and_formats_private_mac_en_zh(
    tmp_path: Path,
) -> None:
    fam_path = tmp_path / "fam.json"
    now = _utc(14, 0, 0)
    s = FamiliarityStore(fam_path)
    # Office colleague host (should NOT count towards home `unconfirmed_lan_count`).
    s.observe_seen("lan:00:11:22:33:44:55", "lan", now)
    s.enrich_lan_host(
        "lan:00:11:22:33:44:55",
        label="colleague-mbp",
        ip="11.10.160.99",
        scene="office",
        ssid="OfficeCorp",
    )
    # Home randomized-MAC guest phone without hostname.
    s.observe_seen("lan:16:2f:94:af:d7:c2", "lan", now)
    s.enrich_lan_host(
        "lan:16:2f:94:af:d7:c2",
        ip="192.168.124.55",
        scene="home",
        ssid="Home5G",
    )
    # Transient 1-sighting street iBeacon passer-by (should NOT inflate `new_ble_count`).
    s.observe_seen("ble:ibeacon:00112233445566778899aabbccddeeff:1:2", "ble", now)
    s.flush(now=now)

    i18n.set_lang("en")
    rep_en = build_weekly_report(
        days=7.0,
        now=now,
        outage_store=OutageStore(tmp_path / "outages.jsonl"),
        familiarity_path=fam_path,
        logs_dirs=[tmp_path],
        active_scene="home",
        active_ssid="Home5G",
    )
    devs_en = rep_en["devices"]
    assert devs_en["unconfirmed_lan_count"] == 1
    assert devs_en["new_ble_count"] == 0
    assert devs_en["top_unconfirmed"][0]["id"] == "Private Wi-Fi Device (16:2f…d7:c2)"
    assert devs_en["top_unconfirmed"][0]["raw_id"] == "16:2f:94:af:d7:c2"

    i18n.set_lang("zh")
    try:
        rep_zh = build_weekly_report(
            days=7.0,
            now=now,
            outage_store=OutageStore(tmp_path / "outages.jsonl"),
            familiarity_path=fam_path,
            logs_dirs=[tmp_path],
            active_scene="home",
            active_ssid="Home5G",
        )
        assert rep_zh["devices"]["top_unconfirmed"][0]["id"] == "随机 MAC 设备 (16:2f…d7:c2)"
    finally:
        i18n.set_lang("en")


# ---------------------------------------------------------------------------
# 6. Copy-Truncate Daemon Log Rotation Preserving Open `launchd` FDs +
#    Non-Blocking Slow Companion Commands Alongside `camera.stop`
# ---------------------------------------------------------------------------


def test_copy_truncate_log_rotation_preserves_open_append_fd_and_0600_mode(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "daemon.err.log"
    # Simulate launchd initially creating the log with 0644 umask and holding an O_APPEND fd.
    raw_fd = os.open(str(log_path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o644)
    os.chmod(log_path, 0o644)
    try:
        orig_ino = os.fstat(raw_fd).st_ino
        os.write(raw_fd, b"X" * 4096)
        daemon._rotate_log_if_needed(log_path, max_bytes=1024)

        prev_path = tmp_path / "daemon.err.log.1"
        assert prev_path.is_file()
        assert prev_path.stat().st_size == 4096
        assert stat.S_IMODE(prev_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(log_path.stat().st_mode) == 0o600
        assert log_path.stat().st_ino == orig_ino
        assert log_path.stat().st_size == 0

        # Subsequent writes on launchd's existing open fd land in `daemon.err.log` (NOT `.1`)!
        os.write(raw_fd, b"fresh-line\n")
        assert log_path.read_bytes() == b"fresh-line\n"
        assert prev_path.stat().st_size == 4096
    finally:
        os.close(raw_fd)


def test_slow_remote_checkup_never_blocks_camera_stop_in_command_poll_loop(
    tmp_path: Path,
) -> None:
    checkup_entered = threading.Event()
    release_checkup = threading.Event()
    stream_closed = threading.Event()

    class _FakeStream:
        def frames(self):
            while not stream_closed.is_set():
                yield {"w": 640, "h": 360, "b64": "AAAA"}
                time.sleep(0.02)

        def close(self) -> None:
            stream_closed.set()

    class _FakeSink:
        def __init__(self) -> None:
            exp = (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()
            self._exp = exp
            self.camera_enabled = True
            self.client = None
            self.commands: list[dict[str, Any]] = [
                {"cmd": "camera.start", "cmd_id": "c-start", "exp": exp, "args": {}},
                {"cmd": "checkup.run", "cmd_id": "c-chk", "exp": exp, "args": {}},
            ]
            self.silent_events: list[dict[str, Any]] = []
            self._unpaired = False

        def is_unpaired(self) -> bool:
            return self._unpaired

        def refresh_camera_enabled(self) -> bool:
            return self.camera_enabled

        def drain_commands(self, *, ws_only: bool = False) -> list[dict[str, Any]]:
            _ = ws_only
            out = list(self.commands)
            self.commands.clear()
            return out

        def offer_media(self, payload: dict[str, Any]) -> bool:
            _ = payload
            return True

        def send_frame(self, payload: dict[str, Any]) -> int:
            _ = payload
            return 200

        def offer_silent(self, payload: dict[str, Any]) -> bool:
            self.silent_events.append(payload)
            return True

        def flush(self, **_kw: Any) -> int:
            return 1

    sink = _FakeSink()

    def _slow_checkup(cmd_id: str) -> dict[str, Any]:
        checkup_entered.set()
        release_checkup.wait(timeout=5.0)
        return {
            "type": "checkup_result",
            "cmd_id": cmd_id,
            "verdict": "clear",
            "score": 100,
        }

    on_fb = cruntime.make_feedback_handler(
        FamiliarityStore(tmp_path / "fam.json"),
        sink=sink,
        on_checkup_run=_slow_checkup,
    )

    async def _exercise() -> float:
        loop_task = asyncio.create_task(
            cruntime.command_poll_loop(
                sink,  # type: ignore[arg-type]
                open_stream=lambda **_kw: _FakeStream(),
                on_feedback=on_fb,
                interval=0.03,
                feedback_interval=0.03,
                enable_ws=False,
            )
        )
        try:
            ok_entered = await asyncio.to_thread(checkup_entered.wait, 2.0)
            assert ok_entered, "checkup.run did not start on background worker"
            # While checkup is blocked in flight, enqueue `camera.stop` and
            # assert the webcam closes in < 0.4s without waiting for checkup!
            t0 = time.monotonic()
            sink.commands.append(
                {"cmd": "camera.stop", "cmd_id": "c-stop", "exp": sink._exp, "args": {}}
            )
            stopped = await asyncio.to_thread(stream_closed.wait, 0.8)
            elapsed = time.monotonic() - t0
            assert stopped, "camera.stop was blocked behind slow checkup.run!"
            return elapsed
        finally:
            release_checkup.set()
            sink._unpaired = True
            loop_task.cancel()
            try:
                await loop_task
            except asyncio.CancelledError:
                pass

    stop_latency_s = asyncio.run(_exercise())
    assert stop_latency_s < 0.5
