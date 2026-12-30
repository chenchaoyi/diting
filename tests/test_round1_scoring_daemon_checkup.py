"""Regression & class-wide guard suite for Desktop Round 1 fixes:
- P0-1: 5-part 7-day health score & outage false-positive chain
  (macOS BSD `/sbin/ping` flags, topological WAN-healthy router ICMP CoPP
  suppression, `launchd` `ProcessType=Standard` + TCP probe scheduler-stall
  guard, macOS sleep/suspend detection + 12s wake grace, calibrated
  non-double-counting weekly score & observed-span `daily_scores`).
- P0-2: `weekly_report.py` flat `FamiliarityStore.flush()` schema compatibility.
- P0-3: Instant `daemon.lock` + `warming_up` status before heavy imports/probes,
  single `WiFiBackend` reuse, `start_daemon(wait_s=20.0)` early-exit fast-fail,
  and `install_launch_agent` bounded lock readiness polling.
- P1-3: `camera_checkup.py` `BonjourPoller` wiring, AirPlay/RAOP RTSP exclusion,
  port-554-only classified non-camera host abstain, and Tapo smart-plug narrowing.
- P1-4: `DesktopStatusThrottle` immediate RTT/grade signature, `CompanionSink`
  in-memory `seq` allocation + batch `.seq` persistence, and empty-list
  `ble_devices=[]` pass-through in `_run_remote_checkup`.
- P1-5: Class-wide `diting.app` copy sweep + EN/ZH parity, `companion status`
  daemon hint, `HelpScreen` bindings/subcommands, off-thread `WeeklyReportScreen`,
  `analyze`/`troubleshoot` `daemon-events.jsonl` fallback, and Homebrew upgrade
  daemon + Menu Bar restoration.
"""

from __future__ import annotations

import asyncio
import fcntl
import inspect
import io
import json
import os
import plistlib
import re
import socket
import subprocess
import time
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.app import App

from diting import camera_checkup, daemon, i18n, update
from diting.camera_checkup import (
    assess_lan_host_camera,
    parse_rtsp_options_banner,
)
from diting.capture import CaptureEngine
from diting.cli import analyze_cmd, companion_cmd, troubleshoot_cmd
from diting.companion.push_policy import PushPolicy
from diting.companion.relay_client import RelayClient
from diting.companion.runtime import (
    DesktopStatusThrottle,
    build_desktop_status_payload,
    run_remote_checkup_sync,
)
from diting.companion.sink import CompanionSink
from diting.companion.state import PairingState, clear_state, seq_path_for
from diting.event_log import EventLogger
from diting.familiarity import FamiliarityStore
from diting.lan import LANHost
from diting.latency import LatencyPoller, LatencySample, detect_latency_spike
from diting.models import Connection
from diting.network import NetworkInventory
from diting.outage_log import OutageRecord, OutageStore, OutageTracker
from diting.tui.info_modals import WeeklyReportScreen, _help_content
from diting.weekly_report import build_weekly_report


class _FakeWiFiBackend:
    def __init__(self, conn: Connection | None = None) -> None:
        self.get_connection_calls = 0
        self._conn = conn or Connection(
            ssid="Studio-5G",
            bssid="aa:bb:cc:11:22:33",
            rssi_dbm=-52,
            noise_dbm=-92,
            tx_rate_mbps=866.0,
            channel=36,
            channel_width_mhz=80,
            channel_band="5 GHz",
            phy_mode="802.11ax",
            security="WPA3 Personal",
            mcs_index=9,
            nss=2,
            timestamp=datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc),
            country_code="CN",
            ip_address="192.168.1.25",
            router_ip="192.168.1.1",
        )

    def get_connection(self) -> Connection | None:
        self.get_connection_calls += 1
        return self._conn

    def scan(self) -> list[Any]:
        return []


def _mk_lan_host(
    *,
    ip: str,
    mac: str,
    vendor: str | None = None,
    hostname: str | None = None,
    bonjour_name: str | None = None,
    bonjour_services: tuple[str, ...] = (),
    device_class: str | None = None,
    upnp_friendly_name: str | None = None,
    upnp_model: str | None = None,
) -> LANHost:
    ts = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    return LANHost(
        mac=mac,
        ip=ip,
        vendor=vendor,
        hostname=hostname,
        bonjour_name=bonjour_name,
        bonjour_services=bonjour_services,
        first_seen=ts,
        last_seen=ts,
        is_gateway=False,
        is_self=False,
        is_randomised_mac=False,
        device_class=device_class,
        upnp_friendly_name=upnp_friendly_name,
        upnp_model=upnp_model,
    )


# ---------------------------------------------------------------------------
# P0-1a: BSD /sbin/ping flags & scheduler-stall TCP probe guard
# ---------------------------------------------------------------------------


def test_macos_bsd_ping_and_ping6_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
        seen_cmds.append(list(cmd))
        return SimpleNamespace(
            returncode=0,
            stdout="64 bytes from 192.168.1.1: icmp_seq=0 ttl=64 time=2.45 ms\n",
            stderr="",
        )

    monkeypatch.setattr("diting.latency.subprocess.run", _fake_run)

    poller = LatencyPoller(gateway_ip="192.168.1.1", ping_path="/sbin/ping")
    v4_sample = poller._ping_once("router", "192.168.1.1")
    v6_sample = poller._ping_once("router", "fe80::1")

    custom_poller = LatencyPoller(
        gateway_ip="192.168.1.1", ping_path="/usr/local/bin/fake-ping"
    )
    custom_sample = custom_poller._ping_once("router", "192.168.1.1")

    assert not v4_sample.lost and v4_sample.rtt_ms == pytest.approx(2.45)
    assert not v6_sample.lost
    assert not custom_sample.lost
    assert seen_cmds[0] == [
        "/sbin/ping",
        "-n",
        "-c",
        "1",
        "-i",
        "0.1",
        "-W",
        "1000",
        "-t",
        "1",
        "192.168.1.1",
    ]
    assert seen_cmds[1] == [
        "/sbin/ping6",
        "-n",
        "-c",
        "1",
        "-i",
        "0.1",
        "fe80::1",
    ]
    assert seen_cmds[2] == [
        "/usr/local/bin/fake-ping",
        "-n",
        "-c",
        "1",
        "-W",
        "1000",
        "192.168.1.1",
    ]


def test_tcp_probe_once_discards_scheduler_inflated_rtt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock_now = [100.0]

    def _clock() -> float:
        return clock_now[0]

    class _FakeSocket:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self.timeout: float | None = None

        def settimeout(self, t: float) -> None:
            self.timeout = t

        def connect(self, _addr: tuple[str, int]) -> None:
            # Simulate Darwin-BG userland thread starvation: kernel connect()
            # succeeded within the 1.0s socket timeout, but Python thread woke
            # up 13.687s later.
            clock_now[0] += 13.687

        def close(self) -> None:
            pass

    monkeypatch.setattr(socket, "socket", _FakeSocket)
    poller = LatencyPoller(
        gateway_ip="192.168.1.1",
        wan_ip="223.5.5.5",
        timeout_s=1.0,
        clock=_clock,
    )

    baseline_samples = [
        poller._record(
            LatencySample(
                ts=datetime.now(timezone.utc),
                target="wan",
                target_ip="223.5.5.5",
                rtt_ms=14.0,
                lost=False,
            )
        )
        for _ in range(5)
    ]
    stalled = poller._record(poller._tcp_probe_once("wan", "223.5.5.5", 53))

    assert stalled.lost is False
    assert stalled.rtt_ms is None
    agg = poller.aggregate("wan")
    assert agg.loss_pct == 0.0
    assert agg.rtt_ms == pytest.approx(14.0)
    assert detect_latency_spike([*baseline_samples, stalled]) is None


# ---------------------------------------------------------------------------
# P0-1b: Topological Gateway ICMP CoPP suppression
# ---------------------------------------------------------------------------


def test_outage_tracker_suppresses_router_icmp_copp_while_wan_healthy() -> None:
    mono = [1000.0]
    wall = [1_800_000_000.0]
    tracker = OutageTracker(
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    # WAN succeeds every second while router drops 6 consecutive ICMP pings (CoPP).
    for step in range(6):
        mono[0] += 1.0
        wall[0] += 1.0
        ts = t0 + timedelta(seconds=step)
        assert (
            tracker.observe_sample(
                target="wan",
                lost=False,
                ts=ts,
                target_ip="223.5.5.5",
            )
            is None
        )
        assert tracker.should_suppress_router_loss(ts=ts) is True
        assert (
            tracker.observe_sample(
                target="router",
                lost=True,
                ts=ts,
                target_ip="192.168.1.1",
            )
            is None
        )

    assert tracker.active_targets == ()
    assert tracker.session_records == []

    # Router starts answering ICMP again — still zero outage billed.
    mono[0] += 1.0
    wall[0] += 1.0
    assert (
        tracker.observe_sample(
            target="router",
            lost=False,
            ts=t0 + timedelta(seconds=7),
            target_ip="192.168.1.1",
        )
        is None
    )
    assert tracker.session_records == []


def test_outage_tracker_still_records_router_outage_when_wan_unconfigured_or_down() -> None:
    mono = [500.0]
    wall = [1_800_000_000.0]
    tracker = OutageTracker(
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    # 1. WAN unconfigured: 3 router losses + recovery MUST record a router outage.
    for step in range(3):
        mono[0] += 1.0
        wall[0] += 1.0
        tracker.observe_sample(
            target="router",
            lost=True,
            ts=t0 + timedelta(seconds=step),
            target_ip="192.168.1.1",
        )
    assert tracker.active_targets == ("router",)
    mono[0] += 1.0
    wall[0] += 1.0
    rec = tracker.observe_sample(
        target="router",
        lost=False,
        ts=t0 + timedelta(seconds=4),
        target_ip="192.168.1.1",
    )
    assert rec is not None
    assert rec.target == "router"
    assert rec.duration_s == pytest.approx(4.0)

    # 2. WAN was healthy, then BOTH WAN and router fail simultaneously.
    mono[0] += 1.0
    wall[0] += 1.0
    tracker.observe_sample(
        target="wan", lost=False, ts=t0 + timedelta(seconds=5), target_ip="1.1.1.1"
    )
    for step in range(6, 10):
        mono[0] += 1.0
        wall[0] += 1.0
        ts = t0 + timedelta(seconds=step)
        tracker.observe_sample(target="wan", lost=True, ts=ts, target_ip="1.1.1.1")
        tracker.observe_sample(
            target="router", lost=True, ts=ts, target_ip="192.168.1.1"
        )
    assert "wan" in tracker.active_targets
    assert "router" in tracker.active_targets


def test_capture_engine_suppresses_router_loss_burst_while_wan_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    samples = [
        LatencySample(
            ts=t0,
            target="wan",
            target_ip="223.5.5.5",
            rtt_ms=11.0,
            lost=False,
        ),
        *[
            LatencySample(
                ts=t0 + timedelta(milliseconds=500 * (i + 1)),
                target="router",
                target_ip="192.168.1.1",
                rtt_ms=None,
                lost=True,
            )
            for i in range(5)
        ],
        *[
            LatencySample(
                ts=t0 + timedelta(seconds=10 + i),
                target="wan",
                target_ip="223.5.5.5",
                rtt_ms=None,
                lost=True,
            )
            for i in range(5)
        ],
    ]

    class _ScriptedLatencyPoller:
        def __init__(self, **_kwargs: Any) -> None:
            self._history: dict[str, list[LatencySample]] = {"router": [], "wan": []}

        def stop(self) -> None:
            pass

        def aggregate(self, target: str) -> Any:
            hist = self._history.get(target, [])
            if not hist:
                return None
            lost_n = sum(1 for s in hist if s.lost)
            rtts = [s.rtt_ms for s in hist if s.rtt_ms is not None]
            return SimpleNamespace(
                rtt_ms=(sum(rtts) / len(rtts)) if rtts else None,
                loss_pct=(100.0 * lost_n / len(hist)),
            )

        async def events(self):
            for s in samples:
                self._history.setdefault(s.target, []).append(s)
                yield s
            raise asyncio.CancelledError

    monkeypatch.setattr("diting.capture.LatencyPoller", _ScriptedLatencyPoller)

    buf = io.StringIO()
    logger = EventLogger(buf)
    engine = CaptureEngine(
        _FakeWiFiBackend(),
        NetworkInventory(),
        logger=logger,
        sensors=frozenset({"wifi", "latency"}),
        gateway_override="192.168.1.1",
        notify=False,
    )
    engine._outage_tracker = OutageTracker(store=OutageStore(Path(os.devnull)))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(engine._latency_consumer())

    emitted_after = [
        json.loads(line)
        for line in buf.getvalue().splitlines()
        if line.strip()
    ]
    assert not [
        e
        for e in emitted_after
        if e.get("type") == "loss_burst" and e.get("target") == "router"
    ]
    assert any(
        e.get("type") == "loss_burst" and e.get("target") == "wan"
        for e in emitted_after
    )


# ---------------------------------------------------------------------------
# P0-1c & P0-1d: launchd ProcessType + macOS Sleep / Lid-Close Suspend Detection
# ---------------------------------------------------------------------------


def test_render_launchd_plist_uses_standard_process_type_and_bundle_id() -> None:
    doc = plistlib.loads(daemon.render_launchd_plist(scene="office"))
    assert doc["ProcessType"] == "Standard"
    assert doc["AssociatedBundleIdentifiers"] == ["dev.ccy.diting.desktop"]


def test_outage_tracker_discards_inflight_on_lid_close_sleep_and_arms_12s_wake_grace() -> None:
    mono = [100.0]
    wall = [1_800_000_000.0]
    tracker = OutageTracker(
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    # Open an active WAN outage right as the Mac lid closes.
    for i in range(3):
        mono[0] += 1.0
        wall[0] += 1.0
        tracker.observe_sample(
            target="wan",
            lost=True,
            ts=t0 + timedelta(seconds=i),
            target_ip="1.1.1.1",
        )
    assert tracker.active_targets == ("wan",)

    # Mac sleeps for 2 hours: wall clock jumps +7200s while monotonic jumps +1.2s.
    mono[0] += 1.2
    wall[0] += 7200.0
    wake_ts = t0 + timedelta(hours=2)
    assert (
        tracker.observe_sample(
            target="wan",
            lost=True,
            ts=wake_ts,
            target_ip="1.1.1.1",
        )
        is None
    )
    assert tracker.active_targets == ()
    assert tracker.session_records == []
    assert tracker.is_in_wake_grace() is True

    # Post-wake Wi-Fi re-association drops inside the 12s grace window are ignored.
    for offset in (2.0, 5.0, 9.0):
        mono[0] += 3.0
        wall[0] += 3.0
        ts = wake_ts + timedelta(seconds=offset)
        assert tracker.observe_link_state(state="disassociated", ts=ts) is None
        assert (
            tracker.observe_sample(
                target="wan", lost=True, ts=ts, target_ip="1.1.1.1"
            )
            is None
        )
    assert tracker.active_targets == ()
    assert tracker.session_records == []

    # Past 12s post-wake grace, genuine outages track normally again.
    mono[0] += 5.0
    wall[0] += 5.0
    assert tracker.is_in_wake_grace() is False
    for step in range(3):
        mono[0] += 1.0
        wall[0] += 1.0
        tracker.observe_sample(
            target="wan",
            lost=True,
            ts=wake_ts + timedelta(seconds=15 + step),
            target_ip="1.1.1.1",
        )
    assert tracker.active_targets == ("wan",)


def test_outage_tracker_resets_on_process_suspend_gap_over_20s() -> None:
    mono = [50.0]
    wall = [1_800_000_000.0]
    tracker = OutageTracker(
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    for step in range(3):
        mono[0] += 1.0
        wall[0] += 1.0
        tracker.observe_sample(
            target="wan", lost=True, ts=t0 + timedelta(seconds=step)
        )
    assert tracker.active_targets == ("wan",)

    # Process SIGSTOP / App Nap stall > 20s where both clocks jump 25s.
    mono[0] += 25.0
    wall[0] += 25.0
    assert (
        tracker.observe_sample(
            target="wan", lost=False, ts=t0 + timedelta(seconds=28)
        )
        is None
    )
    assert tracker.active_targets == ()
    assert tracker.session_records == []
    assert tracker.is_in_wake_grace() is True


# ---------------------------------------------------------------------------
# P0-1e & P0-2: Calibrated Weekly Score + Real FamiliarityStore Schema
# ---------------------------------------------------------------------------


def test_weekly_report_99_893_uptime_with_micro_blips_scores_a_or_b(
    tmp_path: Path,
) -> None:
    ref = datetime(2026, 12, 30, 18, 0, 0, tzinfo=timezone.utc)
    outage_store = OutageStore(tmp_path / "outages.jsonl")
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    events_log = logs_dir / "daemon-events.jsonl"

    # 646.8s total downtime over 7 days = 99.893% uptime across 44 brief <15s micro-blips,
    # each accompanied by an overlapping `loss_burst` event in daemon-events.jsonl.
    log_lines: list[str] = [
        json.dumps(
            {
                "ts": (ref - timedelta(days=6, hours=22)).isoformat(),
                "type": "roam",
            }
        )
    ]
    for idx in range(44):
        start_dt = ref - timedelta(days=6) + timedelta(hours=idx * 3.5)
        end_dt = start_dt + timedelta(seconds=14.7)
        outage_store.append(
            OutageRecord(
                started_at=start_dt.isoformat(),
                ended_at=end_dt.isoformat(),
                duration_s=14.7,
                target="wan",
                cause="loss_burst",
                peak_loss_pct=100.0,
            )
        )
        # Overlapping loss_burst must NOT be double-counted!
        log_lines.append(
            json.dumps(
                {
                    "ts": (start_dt + timedelta(seconds=2)).isoformat(),
                    "type": "loss_burst",
                    "target": "wan",
                }
            )
        )

    # 21 mild latency spikes across 7 days (~3/day -> -3 pts, NOT -15 cap).
    for idx in range(21):
        sp_dt = ref - timedelta(days=6, hours=12) + timedelta(hours=idx * 7)
        log_lines.append(
            json.dumps(
                {
                    "ts": sp_dt.isoformat(),
                    "type": "latency_spike",
                    "target": "wan",
                    "rtt_ms": 240.0,
                }
            )
        )
    events_log.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    report = build_weekly_report(
        days=7.0,
        now=ref,
        outage_store=outage_store,
        familiarity_path=tmp_path / "missing-fam.json",
        logs_dirs=[logs_dir],
    )
    assert report["uptime_pct"] == pytest.approx(99.893, abs=0.01)
    assert report["score"] >= 85
    assert report["grade"] in ("A", "B")

    # Contrast with a genuinely broken network: ~4% downtime (24,200s), 18 long outages,
    # and 120 latency spikes -> must score D or F (<55).
    bad_store = OutageStore(tmp_path / "bad-outages.jsonl")
    bad_logs = tmp_path / "bad-logs"
    bad_logs.mkdir()
    bad_lines: list[str] = [
        json.dumps({"ts": (ref - timedelta(days=6, hours=23)).isoformat(), "type": "roam"})
    ]
    for idx in range(18):
        st = ref - timedelta(days=6) + timedelta(hours=idx * 8)
        en = st + timedelta(seconds=1350.0)
        bad_store.append(
            OutageRecord(
                started_at=st.isoformat(),
                ended_at=en.isoformat(),
                duration_s=1350.0,
                target="wan",
                cause="loss_burst",
                peak_loss_pct=100.0,
            )
        )
    for idx in range(120):
        sp = ref - timedelta(days=6, hours=20) + timedelta(hours=idx * 1.3)
        bad_lines.append(
            json.dumps({"ts": sp.isoformat(), "type": "latency_spike", "rtt_ms": 800.0})
        )
    (bad_logs / "daemon-events.jsonl").write_text(
        "\n".join(bad_lines) + "\n", encoding="utf-8"
    )
    bad_report = build_weekly_report(
        days=7.0,
        now=ref,
        outage_store=bad_store,
        familiarity_path=tmp_path / "missing-fam.json",
        logs_dirs=[bad_logs],
    )
    assert bad_report["score"] < 45
    assert bad_report["grade"] in ("D", "F")


def test_weekly_report_observed_span_excludes_pre_install_days_and_reads_flat_familiarity(
    tmp_path: Path,
) -> None:
    ref = datetime(2026, 12, 30, 15, 0, 0, tzinfo=timezone.utc)
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    # First telemetry line starts 1 day ago (so 5 earlier calendar days were unmonitored).
    (logs_dir / "daemon-events.jsonl").write_text(
        json.dumps({"ts": (ref - timedelta(days=1, hours=2)).isoformat(), "type": "roam"})
        + "\n",
        encoding="utf-8",
    )

    fam_path = tmp_path / "diting-familiarity.json"
    fam = FamiliarityStore(fam_path)
    t_seen = ref - timedelta(hours=6)
    fam.observe_seen("lan:a4:83:e7:aa:bb:cc", "lan", now=t_seen)
    fam.observe_seen("lan:dc:a6:32:11:22:33", "lan", now=t_seen)
    fam.set_trust_state("lan:dc:a6:32:11:22:33", "suspicious", now=t_seen)
    fam.set_alias("lan:dc:a6:32:11:22:33", "Unknown-Pi", now=t_seen)
    fam.observe_seen("ble:sep-tracker-99", "ble", now=t_seen)
    fam.flush(now=t_seen)

    raw_doc = json.loads(fam_path.read_text(encoding="utf-8"))
    assert "records" not in raw_doc  # Real FamiliarityStore writes a flat dict!

    report = build_weekly_report(
        days=7.0,
        now=ref,
        outage_store=OutageStore(tmp_path / "outages.jsonl"),
        familiarity_path=fam_path,
        logs_dirs=[logs_dir],
    )
    assert len(report["daily_buckets"]) == 7
    unmonitored = [b for b in report["daily_buckets"] if not b["monitored"]]
    monitored = [b for b in report["daily_buckets"] if b["monitored"]]
    assert len(unmonitored) == 5
    assert all(b["score"] is None for b in unmonitored)
    assert len(monitored) == 2
    assert len(report["daily_scores"]) == 2

    devs = report["devices"]
    assert devs["new_lan_count"] == 2
    assert devs["new_ble_count"] == 1
    assert devs["unconfirmed_lan_count"] == 2
    assert len(devs["top_unconfirmed"]) == 2
    assert devs["top_unconfirmed"][0]["alias"] == "Unknown-Pi"
    assert devs["top_unconfirmed"][0]["trust_state"] == "suspicious"

    # Legacy {"records": {...}} wrapper remains supported too.
    legacy_path = tmp_path / "legacy-fam.json"
    legacy_path.write_text(json.dumps({"records": raw_doc}), encoding="utf-8")
    legacy_rep = build_weekly_report(
        days=7.0,
        now=ref,
        outage_store=OutageStore(tmp_path / "outages.jsonl"),
        familiarity_path=legacy_path,
        logs_dirs=[logs_dir],
    )
    assert legacy_rep["devices"]["unconfirmed_lan_count"] == 2


# ---------------------------------------------------------------------------
# P0-3: Instant daemon.lock acquisition, single Wi-Fi backend, fast-fail start
# ---------------------------------------------------------------------------


def test_run_daemon_acquires_lock_before_scene_probe_and_reuses_single_backend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend_creations = 0
    shared_backend = _FakeWiFiBackend()

    def _backend_factory() -> _FakeWiFiBackend:
        nonlocal backend_creations
        backend_creations += 1
        return shared_backend

    observed_during_scene_probe: dict[str, Any] = {}

    def _fake_resolve_scene(
        cli_scene: str | None, *, backend: Any = None
    ) -> tuple[str, str, str | None]:
        lock_file = daemon.daemon_lock_path(tmp_path)
        flock_file = daemon.daemon_flock_path(tmp_path)
        status_file = daemon.daemon_status_path(tmp_path)
        observed_during_scene_probe["lock_exists"] = lock_file.is_file()
        observed_during_scene_probe["flock_exists"] = flock_file.is_file()
        observed_during_scene_probe["status"] = (
            json.loads(status_file.read_text(encoding="utf-8"))
            if status_file.is_file()
            else None
        )
        observed_during_scene_probe["passed_backend"] = backend
        return (cli_scene or "office", "auto", None)

    async def _noop_run(self: CaptureEngine, *, duration_s: float | None = None) -> int:
        await asyncio.sleep(0.02)
        return 0

    monkeypatch.setattr("diting.cli._backend.get_wifi_backend", lambda: _backend_factory)
    monkeypatch.setattr("diting.cli.args._resolve_scene_at_startup", _fake_resolve_scene)
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)
    monkeypatch.setattr(CaptureEngine, "run", _noop_run)

    asyncio.run(
        daemon.run_daemon_async(
            root=tmp_path,
            duration_s=0.05,
            cli_scene=None,
            resolve_startup_scene=True,
        )
    )

    assert observed_during_scene_probe["lock_exists"] is True
    assert observed_during_scene_probe["flock_exists"] is True
    assert observed_during_scene_probe["status"]["running"] is True
    assert observed_during_scene_probe["status"]["warming_up"] is True
    assert observed_during_scene_probe["passed_backend"] is shared_backend
    assert backend_creations == 1


def test_start_daemon_default_wait_20s_and_fast_fails_when_child_exits_early(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sig = inspect.signature(daemon.start_daemon)
    assert sig.parameters["wait_s"].default == 20.0

    class _DeadChild:
        pid = 99991

        def poll(self) -> int | None:
            return 1

    monkeypatch.setattr(daemon.subprocess, "Popen", lambda *_a, **_kw: _DeadChild())
    t0 = time.monotonic()
    res = daemon.start_daemon(root=tmp_path, use_launchctl=False)
    elapsed = time.monotonic() - t0
    assert res["started"] is False
    assert elapsed < 0.5


def test_install_launch_agent_polls_until_daemon_lock_ready(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))

    def _fake_launchctl(args: list[str]) -> tuple[int, str]:
        if args and args[0] == "bootstrap":
            # Simulate launchd child writing daemon.lock right after bootstrap.
            rec = {
                "pid": os.getpid(),
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
            (tmp_path / "daemon.lock").write_text(json.dumps(rec), encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(daemon, "_run_launchctl", _fake_launchctl)
    res = daemon.install_launch_agent(
        scene="home",
        root=tmp_path,
        load_with_launchctl=True,
        wait_s=0.5,
    )
    assert res["installed"] is True
    assert res["loaded"] is True
    assert res["running"] is True
    assert res["pid"] == os.getpid()


# ---------------------------------------------------------------------------
# P1-3: camera_checkup.py AirPlay/RAOP exclusion, Tapo plug narrowing, Bonjour
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "banner",
    [
        "RTSP/1.0 200 OK\r\nServer: AirTunes/770.8.1\r\nCSeq: 1\r\n\r\n",
        "RTSP/1.0 403 Forbidden\r\nServer: AirPlay/615.1\r\n\r\n",
        "RTSP/1.0 200 OK\r\nServer: Shairport Sync 4.3.2\r\n\r\n",
    ],
)
def test_camera_checkup_excludes_airplay_rtsp_banners(banner: str) -> None:
    assert parse_rtsp_options_banner(banner) is None
    host = _mk_lan_host(
        ip="192.168.1.40",
        mac="a4:83:e7:10:20:30",
        vendor="Apple",
        device_class="speaker",
        bonjour_name="Living Room HomePod",
    )
    assert (
        assess_lan_host_camera(
            host,
            open_ports=(554,),
            rtsp_banner="__AIRPLAY_RTSP__",
        )
        is None
    )


@pytest.mark.parametrize(
    "dev_class",
    ["speaker", "tv", "laptop", "desktop", "phone", "tablet", "printer"],
)
def test_camera_checkup_abstains_on_port_554_only_non_camera_classes(
    dev_class: str,
) -> None:
    host = _mk_lan_host(
        ip="192.168.1.55",
        mac="a4:83:e7:44:55:66",
        vendor="Apple",
        device_class=dev_class,
        hostname=f"my-{dev_class}.local",
    )
    assert assess_lan_host_camera(host, open_ports=(554,)) is None

    # If the same IP genuinely answers an RTSP camera banner, it MUST still alert!
    cam_banner = parse_rtsp_options_banner(
        "RTSP/1.0 200 OK\r\nServer: Hikvision-Webs\r\n\r\n"
    )
    assert cam_banner is not None
    flagged = assess_lan_host_camera(
        host,
        open_ports=(554,),
        rtsp_banner=cam_banner,
    )
    assert flagged is not None
    assert flagged.confidence == "high"


def test_camera_checkup_tapo_smart_plug_ignored_while_tapo_camera_flagged() -> None:
    plug = _mk_lan_host(
        ip="192.168.1.60",
        mac="54:af:97:11:22:33",
        vendor="TP-Link",
        device_class="smart-home",
        upnp_friendly_name="Tapo P110 Smart Plug",
        upnp_model="Tapo P110",
    )
    assert assess_lan_host_camera(plug, open_ports=(8080,)) is None

    cam = _mk_lan_host(
        ip="192.168.1.61",
        mac="54:af:97:11:22:44",
        vendor="TP-Link",
        upnp_friendly_name="Nursery Tapo C200",
        upnp_model="Tapo C200",
    )
    finding = assess_lan_host_camera(cam, open_ports=(554,))
    assert finding is not None
    assert finding.confidence == "high"


def test_collect_lan_hosts_wires_bonjour_poller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_kwargs: dict[str, Any] = {}

    class _DummyBonjour:
        async def events(self):
            if False:
                yield None

        def stop(self) -> None:
            pass

    class _DummyLANPoller:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.update(kwargs)

        async def events(self):
            yield SimpleNamespace(
                hosts=[_mk_lan_host(ip="192.168.1.99", mac="aa:bb:cc:dd:ee:ff")]
            )

        def stop(self) -> None:
            pass

    monkeypatch.setattr(
        "diting.cli._backend.get_wifi_backend",
        lambda: (lambda: _FakeWiFiBackend()),
    )
    monkeypatch.setattr("diting.mdns.BonjourPoller", _DummyBonjour)
    monkeypatch.setattr("diting.lan.LANInventoryPoller", _DummyLANPoller)

    hosts, err = asyncio.run(camera_checkup._collect_lan_hosts(2.0))
    assert err is None
    assert len(hosts) == 1
    assert isinstance(captured_kwargs.get("bonjour_poller"), _DummyBonjour)


# ---------------------------------------------------------------------------
# P1-4: Companion DesktopStatusThrottle, batch .seq I/O, empty BLE checkup
# ---------------------------------------------------------------------------


def test_desktop_status_throttle_emits_immediately_on_initial_rtt_and_grade_change() -> None:
    mono = [10.0]
    throttle = DesktopStatusThrottle(
        steady_interval_s=300.0,
        min_change_gap_s=5.0,
        monotonic=lambda: mono[0],
    )

    p0 = build_desktop_status_payload(
        online=True,
        link_state="associated",
        ssid="Studio-5G",
        gateway_rtt_ms=None,
        wan_rtt_ms=None,
    )
    assert throttle.should_emit(p0) is True

    # 1.2s later (< 5s min_change_gap_s and < 300s steady_interval_s), first RTT arrives.
    mono[0] += 1.2
    p1 = build_desktop_status_payload(
        online=True,
        link_state="associated",
        ssid="Studio-5G",
        gateway_rtt_ms=2.8,
        wan_rtt_ms=14.6,
    )
    assert throttle.should_emit(p1) is True

    # Steady RTT jitter 1s later does NOT spam the relay.
    mono[0] += 1.0
    p2 = build_desktop_status_payload(
        online=True,
        link_state="associated",
        ssid="Studio-5G",
        gateway_rtt_ms=3.1,
        wan_rtt_ms=15.0,
    )
    assert throttle.should_emit(p2) is False

    # Weekly grade arriving / changing emits immediately.
    mono[0] += 0.8
    p3 = build_desktop_status_payload(
        online=True,
        link_state="associated",
        ssid="Studio-5G",
        gateway_rtt_ms=3.1,
        wan_rtt_ms=15.0,
        weekly_summary={"score": 84, "grade": "B"},
    )
    assert throttle.should_emit(p3) is True


def test_companion_sink_allocates_seq_in_memory_and_persists_once_per_flush(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "diting-companion.json"
    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.save(state_path)
    seq_file = seq_path_for(state_path)

    client = RelayClient(
        st.relay_url,
        st.channel,
        st.relay_token(),
        transport=lambda _url, _headers, _body: 202,
    )
    sink = CompanionSink(st, client, PushPolicy(), state_path=state_path)

    persist_calls = 0
    orig_persist = PairingState.persist_seq

    def _counted_persist(
        self: PairingState,
        path: Path | None = None,
        *,
        min_seq: int | None = None,
    ) -> int:
        nonlocal persist_calls
        persist_calls += 1
        return orig_persist(self, path, min_seq=min_seq)

    monkeypatch.setattr(PairingState, "persist_seq", _counted_persist)

    for _ in range(20):
        payload = build_desktop_status_payload(
            online=True, link_state="associated", ssid="Studio-5G"
        )
        assert sink.offer_silent(payload) is True

    # Zero synchronous disk writes during UI-thread offer_silent() calls!
    assert persist_calls == 0
    assert not seq_file.exists()
    assert st.last_seq == 20

    # Single flush persists .seq once with last_seq == 20.
    sink.flush()
    assert persist_calls == 1
    assert json.loads(seq_file.read_text(encoding="utf-8"))["last_seq"] == 20

    # Unpairing on disk prevents .seq resurrection on subsequent flush/close.
    clear_state(state_path)
    assert not seq_file.exists()
    sink.flush()
    sink.close()
    assert not seq_file.exists()


def test_remote_checkup_passes_empty_ble_list_when_ble_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_ble_arg: dict[str, Any] = {}

    async def _fake_run_room_checkup(**kwargs: Any) -> Any:
        seen_ble_arg["ble_devices"] = kwargs.get("ble_devices")
        return SimpleNamespace(
            verdict="clear",
            lan_findings=(),
            wifi_findings=(),
            ble_findings=(),
            lan_hosts_scanned=0,
            wifi_aps_scanned=0,
            ble_devices_scanned=0,
            ports_probed=True,
            wifi_probed=True,
            ble_probed=True,
            gateway_audit=None,
        )

    monkeypatch.setattr(camera_checkup, "run_room_checkup", _fake_run_room_checkup)
    res = run_remote_checkup_sync("cmd-ble-0", ble_devices=[])
    assert res["type"] == "checkup_result"
    assert seen_ble_arg["ble_devices"] == []


# ---------------------------------------------------------------------------
# P1-5: Class-wide diting.app sweep, EN/ZH parity, CLI fallbacks & brew restore
# ---------------------------------------------------------------------------


def test_class_wide_user_facing_strings_use_diting_app_with_en_zh_parity() -> None:
    # 1. No EN key or ZH translation in i18n.py may instruct users toward diting-tianer.app.
    placeholder_rx = re.compile(r"\{([^{}:!]+)")
    for en_key, zh_val in i18n._ZH.items():
        assert "diting-tianer.app" not in en_key
        assert "diting-tianer.app" not in zh_val
        assert zh_val.strip(), f"Empty ZH translation for {en_key!r}"
        assert set(placeholder_rx.findall(zh_val)).issubset(
            set(placeholder_rx.findall(en_key))
        ), f"Unexpected placeholder in ZH for {en_key!r}"

    # 2. Sweep CLI/TUI modules: only backward-compat bundle lookup files (_helper.py,
    #    setup_cmd.py) may mention legacy `diting-tianer.app`.
    src_root = Path(i18n.__file__).resolve().parent
    allow_legacy_fallback = {
        (src_root / "_helper.py").resolve(),
        (src_root / "cli" / "setup_cmd.py").resolve(),
    }
    for py_file in src_root.rglob("*.py"):
        if py_file.resolve() in allow_legacy_fallback:
            continue
        text = py_file.read_text(encoding="utf-8")
        assert "diting-tianer.app" not in text, (
            f"Unexpected legacy diting-tianer.app reference in {py_file}"
        )


def test_companion_status_mentions_daemon_and_help_screen_documents_w_and_sentinel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_file = tmp_path / "diting-companion.json"
    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.save(state_file)
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))

    out = io.StringIO()
    with redirect_stdout(out):
        companion_cmd._run_companion(["status"])
    assert "diting daemon" in out.getvalue()

    for lang in ("en", "zh"):
        monkeypatch.setenv("DITING_LANG", lang)
        body, _footer = _help_content()
        plain = body.plain
        assert "diting.app" in plain
        assert "diting-tianer.app" not in plain
        for token in ("\n  w ", "daemon", "report", "outages"):
            assert token in plain


def test_weekly_report_screen_loads_off_ui_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_threads: list[int] = []
    main_tid = os.getpid()

    def _fake_build(*, days: float = 7.0) -> dict[str, Any]:
        import threading

        called_threads.append(threading.get_ident())
        return {
            "days": days,
            "score": 96,
            "grade": "A",
            "uptime_pct": 99.98,
            "outage_count": 0,
            "total_downtime_s": 0.0,
            "sparkline": "███████",
            "peak_issue_window": None,
            "attribution": {
                "wan": {"count": 0, "downtime_s": 0.0},
                "router": {"count": 0, "downtime_s": 0.0},
                "wifi": {"count": 0, "downtime_s": 0.0},
            },
            "telemetry": {
                "latency_spikes": 0,
                "loss_bursts": 0,
                "roams": 1,
                "rf_stirs": 0,
            },
            "devices": {
                "new_lan_count": 1,
                "new_ble_count": 2,
                "active_lan_count": 4,
                "unconfirmed_lan_count": 0,
                "top_unconfirmed": [],
            },
        }

    monkeypatch.setattr("diting.weekly_report.build_weekly_report", _fake_build)

    class _HostApp(App[None]):
        def on_mount(self) -> None:
            self.push_screen(WeeklyReportScreen())

    async def _drive() -> str:
        import threading

        ui_tid = threading.get_ident()
        app = _HostApp()
        async with app.run_test(size=(100, 30)) as pilot:
            for _ in range(20):
                await pilot.pause(0.03)
                content = app.screen.query_one("#weekly-content")
                rendered = str(content.render())
                if "96/100" in rendered:
                    assert called_threads and called_threads[0] != ui_tid
                    return rendered
            return str(app.screen.query_one("#weekly-content").render())

    assert main_tid > 0
    rendered_text = asyncio.run(_drive())
    assert "96/100" in rendered_text


def test_analyze_and_troubleshoot_fallback_to_daemon_events_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_cwd = tmp_path / "empty-cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    state_root = tmp_path / "state"
    logs_dir = state_root / "logs"
    logs_dir.mkdir(parents=True)
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))

    now_iso = datetime.now(timezone.utc).isoformat()
    (logs_dir / "daemon-events.jsonl").write_text(
        json.dumps(
            {
                "ts": now_iso,
                "type": "roam",
                "ssid": "Office-5G",
                "from_bssid": "aa:bb:cc:00:00:01",
                "to_bssid": "aa:bb:cc:00:00:02",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    ts_out = io.StringIO()
    with redirect_stdout(ts_out):
        troubleshoot_cmd._run_troubleshoot(["roam", "--json"])
    ts_parsed = json.loads(ts_out.getvalue())
    assert ts_parsed["source"] == "log"
    assert any("1 roams observed" in c["summary"] for c in ts_parsed["checks"])

    out = io.StringIO()
    with redirect_stdout(out):
        analyze_cmd._run_analyze(["--json"])
    parsed = json.loads(out.getvalue())
    assert "daemon-events.jsonl" in json.dumps(parsed)


def test_homebrew_upgrade_restores_daemon_and_menubar_when_active(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir()
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    (agents_dir / "dev.ccy.diting.daemon.plist").write_text("<plist/>", encoding="utf-8")
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))

    fake_brew_dir = tmp_path / "brew-bin"
    fake_brew_dir.mkdir()
    fake_brew = fake_brew_dir / "brew"
    fake_diting = fake_brew_dir / "diting"
    fake_brew.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_diting.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_brew.chmod(0o755)
    fake_diting.chmod(0o755)

    fake_app = tmp_path / "diting.app"
    fake_app.mkdir()

    # Hold an exclusive flock on menubar.lock in a separate child process to
    # verify real kernel flock detection end-to-end.
    menubar_lock = state_root / "menubar.lock"
    holder = subprocess.Popen(
        [
            "python3",
            "-c",
            (
                "import fcntl, sys, time; "
                "f = open(sys.argv[1], 'w'); "
                "fcntl.flock(f, fcntl.LOCK_EX); "
                "sys.stdout.write('ready\\n'); sys.stdout.flush(); "
                "time.sleep(10)"
            ),
            str(menubar_lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "ready"
        assert update._is_menubar_lock_held(state_root) is True

        invocations: list[list[str]] = []

        def _fake_subproc_run(cmd: list[str], **_kwargs: Any) -> SimpleNamespace:
            invocations.append([str(c) for c in cmd])
            return SimpleNamespace(returncode=0)

        monkeypatch.setattr(update, "_is_rosetta_on_arm64", lambda: False)
        monkeypatch.setattr(update.subprocess, "run", _fake_subproc_run)

        rc = update.run_homebrew_upgrade(
            brew_bin=str(fake_brew),
            app_bundle=fake_app,
        )
        assert rc == 0
        assert invocations[0] == [str(fake_brew), "upgrade", "--cask", "diting"]
        assert invocations[1] == [str(fake_diting), "daemon", "install"]
        assert invocations[2] == ["/usr/bin/open", "-g", "-n", str(fake_app)]
    finally:
        holder.terminate()
        holder.wait(timeout=3)

    # Once holder exits, menubar.lock is unlocked and _is_menubar_lock_held is False.
    fd = os.open(str(menubar_lock), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    assert update._is_menubar_lock_held(state_root) is False


# ---------------------------------------------------------------------------
# Round 2 Clean-Room Convergence Guards
# ---------------------------------------------------------------------------


def test_daemon_shutdown_delivers_offline_desktop_status_to_relay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from diting import daemon
    from diting.companion.crypto import open_envelope

    state_root = tmp_path / "state"
    state_root.mkdir()
    comp_path = tmp_path / "diting-companion.json"
    st = PairingState.generate("https://diting-relay.ccy.dev")
    st.save(comp_path)
    monkeypatch.setenv("DITING_COMPANION", "1")
    monkeypatch.setenv("DITING_COMPANION_STATE", str(comp_path))
    monkeypatch.setenv("DITING_STATE_DIR", str(state_root))

    posted_payloads: list[dict[str, Any]] = []

    def _spy_post(
        self: RelayClient,
        envelope: dict[str, Any],
        *_args: Any,
        **_kwargs: Any,
    ) -> int:
        posted_payloads.append(open_envelope(st.key_bytes(), envelope))
        return 202

    monkeypatch.setattr(RelayClient, "_post", _spy_post)
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)

    asyncio.run(
        daemon.run_daemon_async(
            scene="office",
            lan_active_probe=False,
            lan_upnp_fetch=False,
            duration_s=0.35,
            root=state_root,
            backend=_FakeWiFiBackend(),
        )
    )

    desktop_statuses = [
        p for p in posted_payloads if p.get("type") == "desktop_status"
    ]
    assert len(desktop_statuses) >= 2
    assert desktop_statuses[0]["online"] is True
    assert desktop_statuses[-1]["online"] is False
    assert desktop_statuses[-1]["daemon_active"] is False


def test_homebrew_caskroom_daemon_argv_resolves_stable_bin_and_start_daemon_heals_stale_plist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import plistlib
    from diting import daemon

    brew_prefix = tmp_path / "opt" / "homebrew"
    cask_exe = (
        brew_prefix
        / "Caskroom"
        / "diting"
        / "3.1.1"
        / "diting-3.1.1"
        / "libexec"
        / "diting"
        / "diting"
    )
    cask_exe.parent.mkdir(parents=True)
    cask_exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cask_exe.chmod(0o755)
    stable_bin = brew_prefix / "bin" / "diting"
    stable_bin.parent.mkdir(parents=True)
    stable_bin.symlink_to(cask_exe)

    argv = daemon.build_daemon_argv(
        scene="office",
        frozen=True,
        executable=str(cask_exe),
    )
    assert argv[0] == str(stable_bin)

    # Now verify `start_daemon` heals a stale plist pointing to a deleted Caskroom version.
    state_root = tmp_path / "state"
    state_root.mkdir()
    agents_dir = tmp_path / "LaunchAgents"
    agents_dir.mkdir()
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))
    plist_file = agents_dir / "dev.ccy.diting.daemon.plist"
    stale_plist = {
        "Label": daemon.DAEMON_LABEL,
        "ProgramArguments": [
            str(brew_prefix / "Caskroom" / "diting" / "3.0.0" / "diting"),
            "daemon",
            "run",
            "--scene",
            "office",
        ],
    }
    plist_file.write_bytes(plistlib.dumps(stale_plist))

    launchctl_calls: list[list[str]] = []

    def _fake_launchctl(args: list[str]) -> tuple[int, str]:
        launchctl_calls.append(list(args))
        return (0, "")

    monkeypatch.setattr(daemon, "_run_launchctl", _fake_launchctl)
    monkeypatch.setattr(
        daemon,
        "is_daemon_running",
        lambda *_a, **_kw: (len(launchctl_calls) >= 2, {"pid": 4242}),
    )

    res = daemon.start_daemon(root=state_root, use_launchctl=True, wait_s=0.5)
    assert res["started"] is True
    healed = plistlib.loads(plist_file.read_bytes())
    assert "/Caskroom/diting/3.0.0/" not in healed["ProgramArguments"][0]
    assert "--scene" in healed["ProgramArguments"]
    assert "office" in healed["ProgramArguments"]


def test_simultaneous_router_and_wan_outage_records_both_when_wan_recovers_first(
    tmp_path: Path,
) -> None:
    mono = [100.0]
    wall = [1_700_000_000.0]
    store = OutageStore(tmp_path / "simul-outages.jsonl")
    tracker = OutageTracker(
        store=store,
        loss_threshold=3,
        monotonic=lambda: mono[0],
        wall_clock=lambda: wall[0],
    )
    t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    for step in range(4):
        mono[0] += 1.0
        wall[0] += 1.0
        ts = t0 + timedelta(seconds=step)
        tracker.observe_sample(target="wan", lost=True, ts=ts, target_ip="1.1.1.1")
        tracker.observe_sample(
            target="router", lost=True, ts=ts, target_ip="192.168.1.1"
        )
    assert set(tracker.active_targets) == {"router", "wan"}

    # WAN recovery sample arrives 10ms BEFORE router recovery sample.
    mono[0] += 1.0
    wall[0] += 1.0
    t_rec = t0 + timedelta(seconds=5)
    rec_wan = tracker.observe_sample(
        target="wan", lost=False, ts=t_rec, target_ip="1.1.1.1"
    )
    rec_rtr = tracker.observe_sample(
        target="router",
        lost=False,
        ts=t_rec + timedelta(milliseconds=10),
        target_ip="192.168.1.1",
    )
    assert rec_wan is not None and rec_wan.target == "wan"
    assert rec_rtr is not None and rec_rtr.target == "router"


def test_install_sh_detects_menubar_lock_and_helper_scan_errors_use_diting_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from diting import _helper

    repo_root = Path(__file__).resolve().parent.parent
    install_text = (repo_root / "install.sh").read_text(encoding="utf-8")
    assert "MENUBAR_LOCK_PATH=" in install_text
    assert "--setup|-AppleLanguages" in install_text

    def _timeout_run(*_a: Any, **_kw: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd=["diting-app", "scan"], timeout=8.0)

    monkeypatch.setattr(_helper, "_run_helper_subprocess", _timeout_run)
    _res, _meta, err = _helper.scan_with_error("/fake/diting-app", timeout=8.0)
    assert err is not None
    assert "diting.app scan timed out" in err
    assert "diting-tianer" not in err
