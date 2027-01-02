"""Regression & contract tests for Menu Bar actionability, paired mobile peer
identity (`companion.hello`), warm daemon inventory checkup fusion, home
active-subnet unconfirmed scoping, `diting devices`, `diting history`, TUI
startup `EventRing` pre-seeding, and stale Menu Bar version-skew self-healing.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from diting import __version__, i18n
from diting.ble import BLEDevice
from diting.camera_checkup import run_room_checkup
from diting.capture import ALL_SENSORS, CaptureEngine
from diting.cli import main as cli_main
from diting.cli.companion_cmd import _run_companion
from diting.cli.devices_cmd import _run_devices
from diting.cli.history_cmd import _run_history
from diting.cli.outages_cmd import _run_outages
from diting.companion import runtime as companion_runtime
from diting.companion import state as companion_state
from diting.companion.protocol import messages as proto_messages
from diting.daemon import (
    _refresh_stale_menubar_only,
    ble_device_from_inventory_dict,
    daemon_inventory_path,
    daemon_lock_path,
    daemon_status_path,
    lan_host_from_inventory_dict,
    read_daemon_inventory,
    write_daemon_inventory,
    write_daemon_status,
)
from diting.event_log import EventLogger
from diting.events import EventRing, InsightEvent, LANHostSeenEvent, LatencySpikeEvent
from diting.familiarity import FamiliarityStore
from diting.gateway_audit import GatewayAuditReport, UpnpPortMapping
from diting.history_log import (
    load_recent_tui_seed_events,
    query_history,
    render_history_markdown,
)
from diting.lan import LANHost
from diting.models import Connection
from diting.network import NetworkInventory
from diting.outage_log import OutageRecord, OutageStore
from diting.weekly_report import (
    WeeklySummaryCache,
    build_weekly_report,
    compact_weekly_summary,
)


class _DummyBackend:
    def get_connection(self) -> Connection:
        return Connection(
            ssid="HomeWiFi-5G",
            bssid="aa:bb:cc:00:11:22",
            rssi_dbm=-51,
            noise_dbm=-92,
            tx_rate_mbps=866.0,
            channel=36,
            channel_width_mhz=80,
            channel_band="5 GHz",
            phy_mode="802.11ax",
            security="WPA3 Personal",
            mcs_index=9,
            nss=2,
            timestamp=datetime.now(timezone.utc).astimezone(),
            ip_address="192.168.3.15",
            router_ip="192.168.3.1",
        )

    def get_scan_results(self):
        return []

    def permission_state(self) -> str:
        return "granted"


# ---------- 1. Companion `companion.hello` & Peer Identity Registry ----------


def test_companion_hello_protocol_and_peer_registry_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert "companion.hello" in proto_messages.CONTROL_COMMANDS
    assert "companion.hello" in proto_messages.ALLOWED_COMMANDS

    comp_file = tmp_path / "cfg" / "diting-companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(comp_file))
    st = companion_state.PairingState.generate("https://diting-relay.ccy.dev")
    st.save(comp_file)

    # Before any phone scans QR: awaiting_peer is True, peers is empty.
    _run_companion(["status", "--json"])
    doc0 = json.loads(capsys.readouterr().out)
    assert doc0["paired"] is True
    assert doc0["awaiting_peer"] is True
    assert doc0["peers"] == []

    # Simulate incoming sealed `companion.hello` processed by desktop runtime.
    fam = FamiliarityStore(tmp_path / "cfg" / "fam.json")
    handler = companion_runtime.make_feedback_handler(fam, sink=None)
    hello_cmd = proto_messages.validate_command(
        {
            "cmd": "companion.hello",
            "cmd_id": "ctl-hello-1",
            "exp": "2027-01-01T15:00:00+08:00",
            "args": {
                "peer_id": "a1b2c3d4e5f60718",
                "device_name": "ccy's iPhone\x07",
                "device_model": "iPhone 16 Pro",
                "platform": "iOS",
                "os_version": "26.2",
                "app_version": "0.9.3+35",
            },
        }
    )
    handler(hello_cmd)

    peers_file = companion_state.peers_path_for(comp_file)
    assert peers_file.is_file()
    assert stat.S_IMODE(peers_file.stat().st_mode) == 0o600
    peers = companion_state.load_paired_peers(st.channel, state_path=comp_file)
    assert len(peers) == 1
    assert peers[0]["peer_id"] == "a1b2c3d4e5f60718"
    assert peers[0]["device_name"] == "ccy's iPhone"
    assert peers[0]["device_model"] == "iPhone 16 Pro"
    assert peers[0]["app_version"] == "0.9.3+35"

    # Re-announcing same peer_id updates in place without duplicating; cap at 8 peers.
    for idx in range(10):
        companion_state.record_paired_peer(
            st.channel,
            {
                "peer_id": f"peer-{idx:02d}",
                "device_name": f"Phone-{idx}",
                "app_version": "0.9.3",
            },
            state_path=comp_file,
        )
    bounded = companion_state.load_paired_peers(st.channel, state_path=comp_file)
    assert len(bounded) == 8
    assert bounded[0]["peer_id"] == "peer-09"

    # CLI `companion status` surfaces peer identity in JSON and EN/ZH human text.
    _run_companion(["status", "--json"])
    doc1 = json.loads(capsys.readouterr().out)
    assert doc1["awaiting_peer"] is False
    assert len(doc1["peers"]) == 8

    for lang, expected_prefix in (("en", "mobile peer:"), ("zh", "已连接手机：")):
        i18n.set_lang(lang)
        _run_companion(["status"])
        out_txt = capsys.readouterr().out
        assert expected_prefix in out_txt
        assert "Phone-9" in out_txt
    i18n.set_lang("en")

    # Unpair wipes `.peers.json` alongside `diting-companion.json`.
    companion_state.clear_state(comp_file)
    assert not peers_file.exists()
    assert companion_state.load_paired_peers(st.channel, state_path=comp_file) == []


# ---------- 2. Warm Daemon Inventory & Checkup Fusion ----------


def test_warm_daemon_inventory_roundtrip_and_checkup_fusion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_CONFIG_DIR", str(tmp_path / "cfg"))

    now_dt = datetime.now(timezone.utc).astimezone()
    engine = CaptureEngine(
        _DummyBackend(),
        NetworkInventory(aps={}),
        logger=EventLogger.disabled(),
        sensors=ALL_SENSORS,
    )
    engine._latest_connection = _DummyBackend().get_connection()
    engine._latest_lan_subnet = "192.168.3.0/24"
    engine._latest_lan_hosts = [
        LANHost(
            mac="aa:bb:cc:00:00:01",
            ip="192.168.3.1",
            vendor="ASUS",
            hostname="router.asus.com",
            bonjour_name=None,
            bonjour_services=(),
            first_seen=now_dt,
            last_seen=now_dt,
            is_gateway=True,
            is_self=False,
            is_randomised_mac=False,
            device_class="router",
        ),
        LANHost(
            mac="ec:71:db:22:33:44",
            ip="192.168.3.88",
            vendor="Reolink",
            hostname="reolink-cam",
            bonjour_name="Study Camera",
            bonjour_services=("_rtsp._tcp.local.",),
            first_seen=now_dt,
            last_seen=now_dt,
            is_gateway=False,
            is_self=False,
            is_randomised_mac=False,
            upnp_friendly_name="Reolink E1 Pro",
            device_class="camera",
        ),
    ]
    # Separated Apple AirTag offline Find My payload (`4c001219` + status byte kind=1 + 24 bytes).
    airtag_hex = "4c00121910" + ("ab" * 24)
    engine._latest_ble = [
        BLEDevice(
            identifier="00000000-1111-2222-3333-444444444444",
            name=None,
            vendor="Apple",
            vendor_id=0x004C,
            services=(),
            rssi_dbm=-56,
            is_connectable=True,
            first_seen=now_dt,
            last_seen=now_dt,
            ad_count=6,
            type="AirTag",
            manufacturer_hex=airtag_hex,
        )
    ]

    snap = engine.snapshot_inventory()
    # Mark current test PID as live daemon holder in `state_root`.
    daemon_lock_path(state_root).write_text(
        json.dumps({"pid": os.getpid()}),
        encoding="utf-8",
    )
    write_daemon_inventory({"running": True, **snap}, root=state_root)
    inv_file = daemon_inventory_path(state_root)
    assert stat.S_IMODE(inv_file.stat().st_mode) == 0o600

    loaded = read_daemon_inventory(state_root, max_age_s=30.0)
    assert loaded is not None
    rt_host = lan_host_from_inventory_dict(loaded["lan_hosts"][1])
    rt_ble = ble_device_from_inventory_dict(loaded["ble_devices"][0])
    assert rt_host is not None and rt_host.upnp_friendly_name == "Reolink E1 Pro"
    assert rt_ble is not None and rt_ble.manufacturer_hex == airtag_hex

    # Simulate macOS 26 non-GUI subprocess checkup where direct-exec BLE returns
    # 0 advertisements and a short active LAN sweep only sees the gateway!
    import diting.camera_checkup as cc_mod
    import diting.cli._backend as backend_mod

    monkeypatch.setattr(backend_mod, "get_wifi_backend", lambda: _DummyBackend)

    async def _fake_active_lan(_dur: float):
        return [engine._latest_lan_hosts[0]], None

    async def _fake_active_ble(_dur: float):
        return [], "BLE scan unavailable: 0 direct advertisements"

    async def _fake_onvif(*, timeout_s: float = 2.5):
        return []

    async def _fake_ports(ip: str):
        return (554,) if ip == "192.168.3.88" else ()

    async def _fake_banners(ip: str, _ports):
        return ("RTSP/1.0 200 OK", None) if ip == "192.168.3.88" else (None, None)

    async def _fake_gw(gw_ip: str) -> GatewayAuditReport:
        return GatewayAuditReport(
            gateway_ip=gw_ip,
            verdict="findings",
            upnp_igd_found=True,
            upnp_mappings=(
                UpnpPortMapping(
                    protocol="TCP",
                    external_port=51413,
                    internal_client="192.168.3.88",
                    internal_port=51413,
                    description="Transmission",
                    enabled=True,
                    lease_duration=0,
                ),
            ),
            nat_pmp_enabled=False,
            nat_pmp_external_ip=None,
            open_ports=(80,),
            risky_ports=(),
            dns_nxdomain_hijacked=False,
            dns_hijack_ips=(),
            findings=("UPnP IGD has 1 active port-forwarding rule(s)",),
        )

    monkeypatch.setattr(cc_mod, "_collect_lan_hosts", _fake_active_lan)
    monkeypatch.setattr(cc_mod, "_collect_ble_devices", _fake_active_ble)
    monkeypatch.setattr(cc_mod, "probe_onvif_ws_discovery", _fake_onvif)

    report = asyncio.run(
        run_room_checkup(
            include_wifi=False,
            include_ports=True,
            include_ble=True,
            include_gateway=True,
            port_prober=_fake_ports,
            banner_prober=_fake_banners,
            gateway_auditor=_fake_gw,
        )
    )
    assert report.lan_hosts_scanned == 2
    assert report.ble_devices_scanned == 1
    assert len(report.lan_findings) == 1
    assert report.lan_findings[0].ip == "192.168.3.88"
    assert len(report.ble_findings) == 1
    assert report.errors == ()

    # Foreign network guard: if daemon-inventory belongs to a different gateway,
    # checkup must NOT splice foreign warm devices onto the current network!
    write_daemon_inventory(
        {**snap, "running": True, "gateway_ip": "10.99.0.1", "ssid": "OfficeCorp"},
        root=state_root,
    )
    report_foreign = asyncio.run(
        run_room_checkup(
            include_wifi=False,
            include_ports=True,
            include_ble=True,
            include_gateway=False,
            port_prober=_fake_ports,
            banner_prober=_fake_banners,
        )
    )
    assert report_foreign.lan_hosts_scanned == 1
    assert report_foreign.ble_devices_scanned == 0


# ---------- 3. Home Active-Subnet Unconfirmed Scoping & Cache Invalidation ----------


def test_home_active_subnet_scoping_excludes_legacy_office_ghosts_and_invalidates_cache(
    tmp_path: Path,
) -> None:
    now_local = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone(timedelta(hours=8)))
    ts_str = (now_local - timedelta(hours=2)).isoformat()
    day_str = now_local.date().isoformat()
    fam_path = tmp_path / "diting-familiarity.json"

    records: dict[str, dict[str, object]] = {
        # 1. Active home unconfirmed device -> MUST count
        "lan:aa:11:22:33:44:01": {
            "kind": "lan",
            "first_seen_ever": ts_str,
            "last_seen": ts_str,
            "days": [day_str],
            "total_sightings": 5,
            "dwell_ewma_s": 1800.0,
            "last_ip": "192.168.3.42",
            "last_ssid": "HomeWiFi-5G",
            "scenes_seen": ["home"],
            "label": "LivingRoom-TV",
        },
        # 2. Offline 7d home unconfirmed device on same /24 -> MUST count in 7d unconfirmed
        "lan:aa:11:22:33:44:02": {
            "kind": "lan",
            "first_seen_ever": ts_str,
            "last_seen": ts_str,
            "days": [day_str],
            "total_sightings": 2,
            "dwell_ewma_s": 600.0,
            "last_ip": "192.168.3.55",
            "scenes_seen": ["home"],
        },
        # 3. Foreign subnet IP (`10.22.4.9`) without scenes_seen -> MUST be excluded!
        "lan:bb:11:22:33:44:03": {
            "kind": "lan",
            "first_seen_ever": ts_str,
            "last_seen": ts_str,
            "days": [day_str],
            "total_sightings": 4,
            "last_ip": "10.22.4.9",
        },
    }
    # 4. 20 legacy pre-v3.2.2 unattributed MACs (no scenes_seen, no last_ssid, no last_ip)
    for i in range(20):
        records[f"lan:cc:00:00:00:00:{i:02x}"] = {
            "kind": "lan",
            "first_seen_ever": ts_str,
            "last_seen": ts_str,
            "days": [day_str],
            "total_sightings": 1,
        }

    fam_path.write_text(json.dumps(records), encoding="utf-8")
    outage_store = OutageStore(tmp_path / "outages.jsonl")

    clock = [100.0]
    cache = WeeklySummaryCache(ttl_s=60.0, monotonic=lambda: clock[0])
    summary1 = cache.get(
        now=now_local,
        outage_store=outage_store,
        familiarity_path=fam_path,
        logs_dirs=[],
        active_scene="home",
        active_ssid="HomeWiFi-5G",
        active_subnet="192.168.3.0/24",
        active_lan_macs=frozenset({"aa:11:22:33:44:01"}),
    )
    assert summary1["unconfirmed_lan_count"] == 2
    assert summary1["active_unconfirmed_lan_count"] == 1
    assert len(summary1["daily_buckets"]) == 7
    assert summary1["top_unconfirmed"][0]["raw_id"] == "aa:11:22:33:44:01"
    assert summary1["top_unconfirmed"][0]["active_now"] is True

    # Mutate trust on `aa:11:22:33:44:01` 1 second later (well inside 60s TTL):
    # `WeeklySummaryCache` MUST invalidate immediately via `st_mtime_ns`!
    clock[0] = 101.0
    store = FamiliarityStore(fam_path)
    store.set_trust_state("lan:aa:11:22:33:44:01", "confirmed", kind="lan", now=now_local)
    store.flush(now=now_local)
    # Ensure distinct mtime_ns even on coarse filesystems.
    st_stat = fam_path.stat()
    os.utime(fam_path, ns=(st_stat.st_atime_ns, st_stat.st_mtime_ns + 1_000_000))

    summary2 = cache.get(
        now=now_local,
        outage_store=outage_store,
        familiarity_path=fam_path,
        logs_dirs=[],
        active_scene="home",
        active_ssid="HomeWiFi-5G",
        active_subnet="192.168.3.0/24",
        active_lan_macs=frozenset({"aa:11:22:33:44:01"}),
    )
    assert summary2["unconfirmed_lan_count"] == 1
    assert summary2["active_unconfirmed_lan_count"] == 0


# ---------- 4. `diting devices`, `diting history`, `diting outages --raw` & TUI Seed ----------


def test_devices_and_history_cli_workflows_and_outage_artifact_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    state_root = tmp_path / "state"
    logs_dir = state_root / "logs"
    cfg_dir = tmp_path / "cfg"
    logs_dir.mkdir(parents=True)
    cfg_dir.mkdir(parents=True)
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_CONFIG_DIR", str(cfg_dir))

    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    daemon_lock_path(state_root).write_text(
        json.dumps({"pid": os.getpid()}),
        encoding="utf-8",
    )
    write_daemon_inventory(
        {
            "running": True,
            "updated_at": now_utc.isoformat(),
            "scene": "home",
            "ssid": "HomeWiFi-5G",
            "gateway_ip": "192.168.3.1",
            "subnet": "192.168.3.0/24",
            "lan_hosts": [
                {
                    "mac": "aa:bb:cc:00:00:01",
                    "ip": "192.168.3.1",
                    "vendor": "ASUS",
                    "is_gateway": True,
                    "is_self": False,
                    "is_randomised_mac": False,
                    "first_seen": now_utc.isoformat(),
                    "last_seen": now_utc.isoformat(),
                },
                {
                    "mac": "dc:a6:32:11:22:33",
                    "ip": "192.168.3.28",
                    "vendor": "Synology",
                    "upnp_friendly_name": "DiskStation",
                    "is_gateway": False,
                    "is_self": False,
                    "is_randomised_mac": False,
                    "first_seen": now_utc.isoformat(),
                    "last_seen": now_utc.isoformat(),
                },
                {
                    "mac": "16:2f:94:af:d7:c2",
                    "ip": "192.168.3.61",
                    "vendor": None,
                    "is_gateway": False,
                    "is_self": False,
                    "is_randomised_mac": True,
                    "first_seen": now_utc.isoformat(),
                    "last_seen": now_utc.isoformat(),
                },
            ],
            "ble_devices": [],
        },
        root=state_root,
    )

    # Seed `daemon-status.json` so `diting devices trust` also live-refreshes its weekly_summary.
    rep0 = build_weekly_report(logs_dirs=[logs_dir], active_scene="home", active_ssid="HomeWiFi-5G")
    write_daemon_status(
        {
            "running": True,
            "pid": os.getpid(),
            "updated_at": now_utc.isoformat(),
            "scene": "home",
            "ssid": "HomeWiFi-5G",
            "weekly_summary": compact_weekly_summary(rep0),
        },
        root=state_root,
    )

    # 1. `diting devices --unconfirmed --json` lists the 2 non-gateway online hosts.
    _run_devices(["--unconfirmed", "--json"])
    dev_doc = json.loads(capsys.readouterr().out)
    assert dev_doc["counts"]["online_lan"] == 3
    assert dev_doc["counts"]["unconfirmed_lan"] == 2
    assert len(dev_doc["devices"]) == 2

    # 2. `diting devices flag 192.168.3.61 --json` resolves by live IPv4!
    _run_devices(["flag", "192.168.3.61", "--json"])
    flag_doc = json.loads(capsys.readouterr().out)
    assert flag_doc["ok"] is True
    assert flag_doc["key"] == "lan:16:2f:94:af:d7:c2"
    assert flag_doc["trust_state"] == "suspicious"
    assert flag_doc["counts"]["suspicious"] == 1

    # 3. `diting devices trust dc:a6:32:11:22:33 --alias Home-NAS --json` confirms by bare MAC.
    _run_devices(["trust", "dc:a6:32:11:22:33", "--alias", "Home-NAS", "--json"])
    trust_doc = json.loads(capsys.readouterr().out)
    assert trust_doc["trust_state"] == "confirmed"
    assert trust_doc["alias"] == "Home-NAS"
    assert trust_doc["counts"]["unconfirmed_lan"] == 1

    # 4. `diting devices trust-active --json` baselines remaining active online LAN devices.
    _run_devices(["trust-active", "--json"])
    ta_doc = json.loads(capsys.readouterr().out)
    assert ta_doc["confirmed_count"] == 1
    assert ta_doc["counts"]["unconfirmed_lan"] == 0
    refreshed_status = json.loads(daemon_status_path(state_root).read_text(encoding="utf-8"))
    assert refreshed_status["weekly_summary"]["unconfirmed_lan_count"] == 0

    # 5. Seed OutageStore (1 real WAN outage + 1 isolated 12s router ICMP artifact)
    #    and `daemon-events.jsonl` (overlapping loss_burst + standalone latency_spike
    #    + anonymous BLE noise + new LAN host + critical security insight).
    outage_store = OutageStore(cfg_dir / "diting-outages.jsonl")
    monkeypatch.setenv("DITING_OUTAGE_LOG", str(cfg_dir / "diting-outages.jsonl"))
    wan_start = now_utc - timedelta(hours=2)
    wan_end = wan_start + timedelta(seconds=35)
    rtr_start = now_utc - timedelta(hours=1)
    rtr_end = rtr_start + timedelta(seconds=12)
    outage_store.append(
        OutageRecord(
            started_at=wan_start.isoformat(),
            ended_at=wan_end.isoformat(),
            duration_s=35.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
            ssid="HomeWiFi-5G",
            gateway_ip="192.168.3.1",
            target_ip="223.5.5.5",
        )
    )
    outage_store.append(
        OutageRecord(
            started_at=rtr_start.isoformat(),
            ended_at=rtr_end.isoformat(),
            duration_s=12.0,
            target="router",
            cause="loss_burst",
            peak_loss_pct=80.0,
            ssid="HomeWiFi-5G",
            gateway_ip="192.168.3.1",
            target_ip="192.168.3.1",
        )
    )

    # `diting outages --json` suppresses the isolated 12s router artifact, matching weekly report!
    _run_outages(["--json"])
    out_filtered = json.loads(capsys.readouterr().out)
    assert out_filtered["count"] == 1
    assert out_filtered["raw_count"] == 2
    assert out_filtered["isolated_artifacts_suppressed"] == 1

    _run_outages(["--raw", "--json"])
    out_raw = json.loads(capsys.readouterr().out)
    assert out_raw["count"] == 2

    events_jsonl = [
        # Overlaps WAN outage -> MUST be deduplicated from history!
        {
            "ts": (wan_start + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "loss_burst",
            "target": "wan",
            "target_ip": "223.5.5.5",
            "loss_pct": 100.0,
            "lost_in_window": 5,
        },
        # Standalone single-ping latency spike -> suppressed by default calm timeline,
        # visible when `--verbose` is explicitly requested.
        {
            "ts": (now_utc - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "latency_spike",
            "target": "wan",
            "target_ip": "223.5.5.5",
            "rtt_ms": 412.0,
            "loss_pct": 0.0,
        },
        # Anonymous street BLE pass-by -> MUST be suppressed
        {
            "ts": (now_utc - timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "ble_device_seen",
            "identifier": "abcd-1234",
            "name": None,
            "vendor": "Apple",
            "rssi_dbm": -82,
            "familiarity": "new",
        },
        # New LAN arrival -> MUST appear under `devices` with resolved alias `Home-NAS`
        {
            "ts": (now_utc - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "lan_host_seen",
            "mac": "dc:a6:32:11:22:33",
            "ip": "192.168.3.28",
            "vendor": "Synology",
            "is_randomised_mac": False,
            "familiarity": "new",
        },
        # Security threat insight -> MUST appear under `security`
        {
            "ts": (now_utc - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "insight",
            "code": "evil_twin",
            "severity": "critical",
            "detail": {"ssid": "HomeWiFi-5G", "bssid": "de:ad:be:ef:00:01"},
        },
    ]
    (logs_dir / "daemon-events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events_jsonl) + "\n",
        encoding="utf-8",
    )

    _run_history(["--since", "24h", "--json"])
    hist_doc = json.loads(capsys.readouterr().out)
    assert hist_doc["counts"] == {
        "all": 3,
        "outages": 1,
        "network": 0,
        "devices": 1,
        "security": 1,
    }
    # Overlapping loss_burst, single-ping latency_spike, and anonymous BLE pass-by were suppressed!
    ev_types = [e["event_type"] for e in hist_doc["entries"]]
    assert "loss_burst" not in ev_types
    assert "latency_spike" not in ev_types
    assert "ble_device_seen" not in ev_types
    assert any("Home-NAS" in e["title"] for e in hist_doc["entries"])

    _run_history(["--since", "24h", "--verbose", "--json"])
    hist_spikes_doc = json.loads(capsys.readouterr().out)
    assert hist_spikes_doc["counts"] == {
        "all": 4,
        "outages": 1,
        "network": 1,
        "devices": 1,
        "security": 1,
    }
    assert "latency_spike" in [e["event_type"] for e in hist_spikes_doc["entries"]]

    # Search filter + Markdown export in ZH
    i18n.set_lang("zh")
    res_zh = query_history(since_s=86400.0, category="outages")
    md_zh = render_history_markdown(res_zh)
    assert "运营商外网中断" in md_zh
    assert "处置建议" in md_zh
    i18n.set_lang("en")

    # TUI startup EventRing pre-seed reconstructs typed Event instances oldest->newest.
    seed_events = load_recent_tui_seed_events([logs_dir], since_s=86400.0)
    ring = EventRing()
    ring.extend(seed_events)
    snap_ring = ring.snapshot()
    assert any(isinstance(ev, InsightEvent) for ev in snap_ring)
    assert any(isinstance(ev, LANHostSeenEvent) for ev in snap_ring)
    assert any(isinstance(ev, LatencySpikeEvent) for ev in snap_ring)

    # Strict `--json` usage error contract on `devices` and `history`.
    for bad_argv in (
        ["diting", "devices", "--bogus", "--json"],
        ["diting", "history", "--category", "invalid", "--json"],
    ):
        monkeypatch.setattr("sys.argv", bad_argv)
        with pytest.raises(SystemExit) as exc_info:
            cli_main()
        assert exc_info.value.code == 2
        err_obj = json.loads(capsys.readouterr().err)
        assert err_obj["code"] == 2


# ---------- 5. Stale Menu Bar Bundle Version-Skew Self-Healing ----------


def test_refresh_stale_menubar_terminates_and_relaunches_only_on_version_skew(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    import diting.daemon as daemon_mod
    import diting.update as update_mod

    fake_bundle = tmp_path / "diting.app"
    fake_bundle.mkdir()
    launched: list[list[str]] = []
    terminated: list[Path] = []

    monkeypatch.setattr(update_mod, "_is_menubar_lock_held", lambda _root: True)
    monkeypatch.setattr(update_mod, "_read_menubar_lock_pid", lambda _root: 42424)
    monkeypatch.setattr(
        update_mod,
        "_terminate_menubar_and_wait_lock_release",
        lambda root, **_kw: terminated.append(root),
    )
    monkeypatch.setattr(
        daemon_mod,
        "_resolve_menubar_bundle_and_exe",
        lambda: (fake_bundle, str(fake_bundle / "Contents/MacOS/diting-app")),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda argv, **_kw: launched.append(list(argv)),
    )

    # Matching version -> untouched!
    monkeypatch.setattr(daemon_mod, "_running_menubar_bundle_version", lambda _pid: __version__)
    assert _refresh_stale_menubar_only(tmp_path) is False
    assert terminated == []
    assert launched == []

    # Outdated pre-upgrade Menu Bar (`3.0.0` != `__version__`) -> terminated & relaunched!
    monkeypatch.setattr(daemon_mod, "_running_menubar_bundle_version", lambda _pid: "3.0.0")
    assert _refresh_stale_menubar_only(tmp_path) is True
    assert terminated == [tmp_path]
    assert launched == [["/usr/bin/open", "-g", "-n", str(fake_bundle)]]
