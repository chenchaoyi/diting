"""Core behavioral & regression tests for `capture.py`, `lan.py`, `lan_actions.py`,
`threats.py`, `_watchdog.py`, `cli/daemon_cmd.py`, and `cli/sensors_cmd.py`."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from diting import _watchdog, lan, lan_actions
from diting.ble import BLEDevice
from diting.capture import CaptureEngine
from diting.cli.daemon_cmd import _run_daemon_cmd
from diting.event_log import EventLogger
from diting.familiarity import FamiliarityStore
from diting.models import Connection
from diting.network import NetworkInventory
from diting.poller import RoamEvent
from diting.threats import ThreatEngine, _security_rank


class _MinimalBackend:
    name = "minimal"
    _helper_path = None

    def get_connection(self) -> Connection | None:
        return None

    def scan(self):
        return []

    def permission_state(self):
        return "granted"


def test_capture_engine_fire_network_change_resets_bonjour_and_forwards_active_ble(
    tmp_path: Path,
) -> None:
    """Regression guard (Bug 4): `CaptureEngine._fire_network_change()` must reset
    `self._bonjour.reset_network()` (mirroring `DitingApp._fire_network_change`),
    clear event throttle cooldowns, and forward active BLE devices to `ThreatEngine`."""
    fam = FamiliarityStore(tmp_path / "fam.json")
    threats = ThreatEngine(follows_min_locations=2, cooldown_s=60.0)
    logger = EventLogger.disabled()
    logger.set_familiarity_store(fam)
    logger.add_observer(threats.observe)

    eng = CaptureEngine(
        _MinimalBackend(),
        NetworkInventory(),
        logger=logger,
        sensors=frozenset({"wifi", "mdns", "ble"}),
    )
    eng._familiarity = fam
    eng._threat_engine = threats
    reset_calls = {"n": 0}
    eng._bonjour = SimpleNamespace(  # type: ignore[assignment]
        reset_network=lambda: reset_calls.__setitem__("n", reset_calls["n"] + 1),
        stop=lambda: None,
    )
    eng._last_event_at["latency_spike:wan"] = 123.0

    t0 = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
    airtag = BLEDevice(
        identifier="aa-bb-cc-01",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=("FD44",),
        rssi_dbm=-58,
        is_connectable=True,
        first_seen=t0,
        last_seen=t0,
        ad_count=4,
        type="AirTag",
        device_class="Tracker",
        manufacturer_hex="4c00121910" + "ab" * 24,
    )
    eng._latest_ble = [airtag]

    conn_a = Connection(
        ssid="HomeWiFi",
        bssid="11:22:33:44:55:01",
        rssi_dbm=-50,
        noise_dbm=-92,
        tx_rate_mbps=300.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Personal",
        mcs_index=7,
        nss=2,
        timestamp=t0,
        router_ip="192.168.1.1",
    )
    conn_b = Connection(
        ssid="CoffeeWiFi",
        bssid="66:77:88:99:aa:02",
        rssi_dbm=-55,
        noise_dbm=-92,
        tx_rate_mbps=144.0,
        channel=6,
        channel_width_mhz=20,
        channel_band="2.4 GHz",
        phy_mode="802.11ax",
        security="Open",
        mcs_index=5,
        nss=2,
        timestamp=t0 + timedelta(minutes=10),
        router_ip="10.0.0.1",
    )
    from diting.events import BLEDeviceSeenEvent

    eng._latest_connection = conn_a
    logger.emit_ble_device_seen(
        BLEDeviceSeenEvent(
            timestamp=t0,
            identifier=airtag.identifier,
            name=None,
            vendor=airtag.vendor,
            vendor_id=airtag.vendor_id,
            rssi_dbm=-58,
            service_categories=("Find My",),
            device_type="AirTag",
            device_class="Tracker",
            at_launch=False,
            manufacturer_hex=airtag.manufacturer_hex,
            service_data_id=None,
        )
    )
    eng._latest_connection = conn_b
    eng._fire_network_change(
        previous_router_ip="192.168.1.1",
        new_router_ip="10.0.0.1",
        previous_ssid="HomeWiFi",
        previous_bssid="11:22:33:44:55:01",
    )

    assert reset_calls["n"] == 1
    assert eng._last_event_at == {}
    alerts = threats.collect(t0 + timedelta(minutes=10, seconds=5))
    assert any(a.code == "follows_you" for a in alerts)


def test_quick_ping_and_lan_ping_one_pass_numeric_dash_n_and_guard_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard (Bug 5): both `lan_actions.quick_ping` and `lan._ping_one`
    must pass `-n` to `/sbin/ping` so unresponsive LAN reverse-DNS never stalls
    ICMP probes; `scan_common_ports` rejects `.0`/`.255`/CGNAT/off-subnet targets."""
    recorded_argvs: list[tuple[str, ...]] = []

    class _FakePingProc:
        returncode = 0

        async def communicate(self):
            return (
                b"64 bytes from 192.168.1.20: icmp_seq=0 ttl=64 time=2.50 ms\n"
                b"Request timeout for icmp_seq 1\n"
                b"64 bytes from 192.168.1.20: icmp_seq=2 ttl=64 time=4.50 ms\n",
                b"",
            )

        def kill(self):
            pass

        async def wait(self):
            return 0

    async def _fake_exec(*argv, **_kwargs):
        recorded_argvs.append(tuple(str(a) for a in argv))
        return _FakePingProc()

    async def _run():
        monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
        summary = await lan_actions.quick_ping("192.168.1.20", count=3, timeout_ms=500)
        assert summary.ok == 2
        assert summary.total == 3
        assert summary.avg_ms == pytest.approx(3.5)

        reachable, rtt_ms, ttl = await lan._ping_one("192.168.1.20", timeout_ms=400)
        assert reachable is True
        assert rtt_ms == pytest.approx(2.5)
        assert ttl == 64

        assert len(recorded_argvs) == 2
        for argv in recorded_argvs:
            assert argv[0] == "/sbin/ping"
            assert "-n" in argv, f"missing -n flag in ping invocation: {argv}"

        # Timeout path kills and reaps subprocess cleanly
        class _HungProc:
            returncode = None
            killed = False

            async def communicate(self):
                await asyncio.sleep(10)
                return b"", b""

            def kill(self):
                self.killed = True
                self.returncode = -9

            async def wait(self):
                return -9

        hung = _HungProc()

        async def _hung_exec(*_a, **_kw):
            return hung

        monkeypatch.setattr(asyncio, "create_subprocess_exec", _hung_exec)
        monkeypatch.setattr(lan_actions.asyncio, "wait_for", _immediate_timeout)
        timed_out = await lan_actions.quick_ping("192.168.1.20", count=2, timeout_ms=200)
        assert timed_out.ok == 0 and timed_out.avg_ms is None
        assert hung.killed is True

        # Port scan target validation: reject .0, .255, CGNAT, off-subnet, IPv6
        for bad_ip in (
            "192.168.1.0",
            "192.168.1.255",
            "100.64.0.10",
            "192.168.2.10",
            "fe80::1",
        ):
            with pytest.raises(ValueError):
                await lan_actions.scan_common_ports(
                    bad_ip,
                    allowed_subnet="192.168.1.0/24",
                )

    async def _immediate_timeout(coro, timeout):
        coro.close()
        raise asyncio.TimeoutError

    asyncio.run(_run())


def test_lan_poller_evicts_previous_mac_on_same_ip_takeover_or_dhcp_reuse() -> None:
    """Regression guard (Bug 6): when a new MAC claims an IPv4 address currently
    held by another MAC in `self._state` (DHCP lease reuse or gateway MAC change),
    the displaced MAC entry must be evicted immediately so two active `LANHost`
    rows never share one IP (nor two `is_gateway=True` rows coexist)."""
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Office",
        bssid="aa:bb:cc:00:00:01",
        rssi_dbm=-50,
        noise_dbm=-92,
        tx_rate_mbps=400.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Personal",
        mcs_index=7,
        nss=2,
        timestamp=t0,
        ip_address="192.168.1.50",
        router_ip="192.168.1.1",
        interface_mac="aa:bb:cc:dd:ee:50",
    )
    poller = lan.LANInventoryPoller(connection_provider=lambda: conn, sweep_interval_s=60.0)

    async def _run():
        await poller._merge_arp_into_state(
            [
                ("192.168.1.1", "00:11:22:33:44:01", "en0"),
                ("192.168.1.80", "00:11:22:33:44:80", "en0"),
            ],
            conn=conn,
            now=t0,
        )
        poller.drain_transitions()

        # 30 seconds later (well within 300s _HOST_LEFT_TIMEOUT_S), router hardware
        # failover swaps gateway MAC on 192.168.1.1 AND a new phone claims 192.168.1.80.
        await poller._merge_arp_into_state(
            [
                ("192.168.1.1", "00:11:22:33:44:02", "en0"),
                ("192.168.1.80", "00:11:22:33:44:99", "en0"),
            ],
            conn=conn,
            now=t0 + timedelta(seconds=30),
        )
        hosts = poller.snapshot_hosts()
        ips = [h.ip for h in hosts]
        assert ips.count("192.168.1.1") == 1, f"duplicate gateway IP rows: {hosts}"
        assert ips.count("192.168.1.80") == 1, f"duplicate host IP rows: {hosts}"
        gw_rows = [h for h in hosts if h.is_gateway]
        assert len(gw_rows) == 1 and gw_rows[0].mac == "00:11:22:33:44:02"

        transitions = poller.drain_transitions()
        left_macs = [e.mac for e in transitions if isinstance(e, lan.LANHostLeftEvent)]
        seen_macs = [e.mac for e in transitions if isinstance(e, lan.LANHostSeenEvent)]
        assert "00:11:22:33:44:80" in left_macs
        assert "00:11:22:33:44:01" not in left_macs  # gateway never emits seen/left noise
        assert "00:11:22:33:44:99" in seen_macs

    asyncio.run(_run())


@pytest.mark.parametrize(
    ("strong_sec", "expected_rank"),
    [
        ("WPA3 Personal", 4),
        ("WPA3 Enterprise", 4),
        ("OWE", 4),
        ("OWE Transition", 4),
        ("WPA2 Personal", 3),
        ("WPA2 Enterprise", 3),
        ("Enterprise", 3),
        ("Personal", 3),
        ("WPA Personal", 2),
        ("WEP", 1),
        ("Dynamic WEP", 1),
        ("Open", 0),
    ],
)
def test_threat_engine_ranks_all_corewlan_security_modes_and_detects_downgrade(
    strong_sec: str,
    expected_rank: int,
) -> None:
    """Regression guard (Bug 7): every security string emitted by
    `macos_backend._SECURITY` (including bare `'Enterprise'`, `'Personal'`,
    `'OWE'`, and `'OWE Transition'`) must rank deterministically so downgrades
    to `'Open'` always fire `security_downgrade`."""
    assert _security_rank(strong_sec) == expected_rank
    if expected_rank == 0:
        return
    eng = ThreatEngine(cooldown_s=60.0)
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    eng.observe(
        {
            "type": "link_state",
            "state": "associated",
            "ssid": "CorpNet",
            "bssid": "aa:bb:cc:00:00:01",
            "security": strong_sec,
        }
    )
    logger = EventLogger.disabled()
    logger.add_observer(eng.observe)
    logger.emit_roam(
        RoamEvent(
            timestamp=t0,
            previous_bssid="aa:bb:cc:00:00:01",
            previous_channel=36,
            new_bssid="aa:bb:cc:00:00:02",
            new_channel=6,
            previous_ssid="CorpNet",
            new_ssid="CorpNet",
            security="Open",
        ),
        kind="inter_ap",
        ssid="CorpNet",
    )
    alerts = eng.collect(t0)
    assert any(a.code == "security_downgrade" for a in alerts), (
        f"missed security_downgrade from {strong_sec!r} -> 'Open'"
    )


def test_silence_clock_eviction_and_daemon_cli_branches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercises `SilenceClock` capacity eviction and `cli/daemon_cmd.py` human/JSON
    status, logs, stop/start/restart failure exit codes, and invalid options."""
    clk = _watchdog.SilenceClock(window_s=30, max_entries=128)
    for idx in range(160):
        assert clk.should_fire("insight", f"target-{idx}", float(idx)) is True
    assert len(clk._last_fired_at) <= 128

    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))

    _run_daemon_cmd(["--help"])
    assert "daemon" in capsys.readouterr().out.lower()

    # Invalid -n and --duration flags
    for bad in (["logs", "-n", "0", "--json"], ["run", "--duration", "0s", "--json"], ["bogus", "--json"]):
        with pytest.raises(SystemExit) as exc:
            _run_daemon_cmd(bad)
        assert exc.value.code == 2
        assert json.loads(capsys.readouterr().err)["code"] == 2

    # Human status while stopped
    _run_daemon_cmd(["status"])
    assert "stopped" in capsys.readouterr().out.lower()

    # Stop when already stopped (human + JSON)
    _run_daemon_cmd(["stop"])
    assert "not running" in capsys.readouterr().out.lower()
    with pytest.raises(SystemExit) as exc_stop:
        _run_daemon_cmd(["stop", "--json"])
    assert exc_stop.value.code == 0
    assert json.loads(capsys.readouterr().out)["stopped"] is True

    # Start failure exits 1 in both JSON and human modes
    from diting import daemon as daemon_mod

    monkeypatch.setattr(
        daemon_mod,
        "start_daemon",
        lambda **_kw: {"started": False, "already_running": False, "pid": None},
    )
    with pytest.raises(SystemExit) as exc_start:
        _run_daemon_cmd(["start", "--json"])
    assert exc_start.value.code == 1
    assert json.loads(capsys.readouterr().out)["started"] is False
