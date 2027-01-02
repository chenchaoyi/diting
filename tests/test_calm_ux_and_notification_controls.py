from __future__ import annotations

import asyncio
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from diting import (
    _watchdog,
    camera_checkup,
    daemon,
    gateway_audit,
    history_log,
    i18n,
    notify_prefs,
    threats,
    weekly_report,
)
from diting.cli.notify_cmd import _run_notify_cmd
from diting.companion import push_policy, runtime
from diting.companion.protocol.messages import CONTROL_COMMANDS, validate_command
from diting.familiarity import FamiliarityStore
from diting.lan import LANHost
from diting.outage_log import OutageRecord, OutageStore


def _load_calm_ux_script():
    script_path = Path(__file__).resolve().parent.parent / "scripts/check_calm_ux.py"
    spec = importlib.util.spec_from_file_location("check_calm_ux", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_notification_prefs_modes_snooze_quiet_hours_and_hot_reload(tmp_path: Path) -> None:
    prefs_path = tmp_path / "notifications.json"
    store = notify_prefs.NotificationPrefsStore(path=prefs_path)

    # Default calm posture: important, desktop_banners=False, mobile_push=True, rf=False, cooldown=900s
    p0 = store.snapshot()
    assert p0["mode"] == "important"
    assert p0["desktop_banners"] is False
    assert p0["mobile_push"] is True
    assert p0["cooldown_s"] == 900
    assert p0["categories"]["rf"] is False

    t_now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    evil_twin = {"type": "insight", "code": "evil_twin", "severity": "critical"}
    router_spike = {"type": "insight", "code": "latency_without_loss", "severity": "note"}
    sustained_loss = {
        "type": "insight",
        "code": "loss_observed",
        "severity": "warn",
        "detail": {"bursts": 2},
    }
    new_lan = {"type": "lan_host_seen", "mac": "aa:bb:cc:11:22:33", "familiarity": "first_time"}

    assert store.allows_alert(evil_twin, surface="mobile", now=t_now)[0] is True
    assert store.allows_alert(evil_twin, surface="desktop", now=t_now)[0] is False
    assert store.allows_alert(router_spike, surface="mobile", now=t_now)[0] is False
    assert store.allows_alert(sustained_loss, surface="mobile", now=t_now)[0] is True
    assert store.allows_alert(new_lan, surface="mobile", scene="home", now=t_now)[0] is True
    assert store.allows_alert(new_lan, surface="mobile", scene="office", now=t_now)[0] is False

    # External edit hot-reloads via st_mtime_ns and enforces OFF = OFF even for critical threats
    prefs_path.write_text(
        json.dumps({"mode": "off", "desktop_banners": True, "mobile_push": True}),
        encoding="utf-8",
    )
    assert store.snapshot()["mode"] == "off"
    assert store.allows_alert(evil_twin, surface="mobile", now=t_now)[0] is False
    assert store.allows_alert(evil_twin, surface="desktop", now=t_now)[0] is False

    # Quiet hours suppress routine alerts at 02:30 while letting critical threats break through
    store.save(
        {
            "mode": "important",
            "mobile_push": True,
            "quiet_hours": {
                "enabled": True,
                "start_min": 23 * 60,
                "end_min": 8 * 60,
                "tz_offset_min": 0,
            },
        }
    )
    t_night = datetime(2027, 1, 2, 2, 30, tzinfo=timezone.utc)
    assert store.allows_alert(new_lan, surface="mobile", scene="home", now=t_night)[0] is False
    assert store.allows_alert(evil_twin, surface="mobile", scene="home", now=t_night)[0] is True


def test_diting_notify_cli_verbs_and_pure_json_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prefs_file = tmp_path / "notifications.json"
    monkeypatch.setenv("DITING_NOTIFY_PREFS", str(prefs_file))

    def run_ok(args: list[str]) -> dict:
        _run_notify_cmd(args)
        return json.loads(capsys.readouterr().out)

    out0 = run_ok(["--json"])
    assert out0["mode"] == "important"

    out1 = run_ok(["mode", "threats_only", "--json"])
    assert out1["mode"] == "threats_only"

    out2 = run_ok(["snooze", "2h", "--json"])
    assert out2["snoozed"] is True

    out3 = run_ok(["resume", "--json"])
    assert out3["snoozed"] is False

    out4 = run_ok(["cooldown", "30m", "--json"])
    assert out4["cooldown_s"] == 1800


def test_push_policy_and_companion_runtime_notifications_configure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_file = tmp_path / "notifications.json"
    monkeypatch.setenv("DITING_NOTIFY_PREFS", str(prefs_file))
    assert "notifications.configure" in CONTROL_COMMANDS

    store = notify_prefs.NotificationPrefsStore(path=prefs_file)
    pol = push_policy.PushPolicy(prefs=store, scene_provider=lambda: "home")

    noisy_insight = {
        "type": "insight",
        "code": "latency_without_loss",
        "severity": "note",
        "title": "Router spike",
    }
    assert pol.should_push(noisy_insight, now=1000.0) is True
    assert pol.is_silent(noisy_insight, now=1000.0) is True

    evil_twin = {
        "type": "insight",
        "code": "evil_twin",
        "severity": "critical",
        "title": "Evil twin AP",
    }
    assert pol.should_push(evil_twin, now=1001.0) is True
    assert pol.is_silent(evil_twin, now=1001.0) is False

    # Remote `notifications.configure` command from mobile updates Mac notifications.json
    pushed_acks: list[dict[str, object]] = []

    class _FakeSink:
        def offer_silent(self, ev: dict[str, object]) -> None:
            pushed_acks.append(ev)

    cmd = validate_command(
        {
            "cmd": "notifications.configure",
            "cmd_id": "cmd_np_01",
            "exp": "2027-01-02T14:00:00+00:00",
            "args": {
                "mode": "off",
                "mobile_push": False,
                "cooldown_s": 1800,
                "categories": {"security": False, "rf": False},
            },
        }
    )
    handled = runtime.apply_control_command(cmd, sink=_FakeSink())  # type: ignore[arg-type]
    assert isinstance(handled, dict) and handled.get("ok") is True
    assert any(
        ev.get("type") == "command_ack" and ev.get("ok") is True
        for ev in pushed_acks
    )
    updated = store.snapshot()
    assert updated["mode"] == "off"
    assert updated["mobile_push"] is False
    assert updated["cooldown_s"] == 1800
    # Once mode == "off", PushPolicy downgrades to silent so APNs never rings ("OFF means OFF")
    assert pol.is_silent(evil_twin, now=2000.0) is True


def test_weekly_report_excludes_laptop_away_from_wifi_commute_disassociations(tmp_path: Path) -> None:
    now_dt = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    outages_file = tmp_path / "diting-outages.jsonl"
    ostore = OutageStore(outages_file)

    # Two 1h+ laptop commute disassociations + one genuine 6s WAN blip
    for start_off, dur, target, cause, ssid in (
        (50_000, 6144.0, "wifi", "disassociated", None),
        (30_000, 3679.0, "wifi", "disassociated", None),
        (10_000, 6.0, "wan", "loss_burst", "Home-5G"),
    ):
        st = now_dt - timedelta(seconds=start_off)
        en = st + timedelta(seconds=dur)
        ostore.append(
            OutageRecord(
                started_at=st.isoformat(),
                ended_at=en.isoformat(),
                duration_s=dur,
                target=target,
                cause=cause,
                peak_loss_pct=100.0,
                ssid=ssid,
            )
        )

    fam_file = tmp_path / "fam.json"
    fam_file.write_text("{}", encoding="utf-8")
    report = weekly_report.build_weekly_report(
        days=7.0,
        now=now_dt,
        outage_store=ostore,
        familiarity_path=fam_file,
        logs_dirs=[tmp_path / "empty_logs"],
    )
    compact = weekly_report.compact_weekly_summary(report)
    assert compact["wifi_outages"] == 0, "Multi-minute away-from-Wi-Fi commute intervals must not count as Wi-Fi outages"
    assert compact["wan_outages"] == 1
    assert report["outage_count"] == 1
    assert report["score"] >= 95
    assert report["grade"] == "A"


def test_history_log_first_time_familiarity_bucketing_spike_filter_and_clean_copy(tmp_path: Path) -> None:
    outages_file = tmp_path / "outages.jsonl"
    ostore = OutageStore(outages_file)
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    events_file = logs_dir / "daemon-events.jsonl"

    now_dt = datetime.now(timezone.utc)
    iso = now_dt.isoformat()
    raw_events = [
        # Single-ping transient latency spike (<250ms, streak=1) -> suppressed by default
        {
            "ts": iso,
            "type": "latency_spike",
            "target": "gateway",
            "rtt_ms": 95.0,
            "baseline_ms": 6.0,
            "streak": 1,
        },
        # High latency spike (>=250ms) -> retained under `network`
        {
            "ts": iso,
            "type": "latency_spike",
            "target": "wan",
            "rtt_ms": 320.0,
            "baseline_ms": 15.0,
            "streak": 3,
        },
        # Non-security noisy insight (`latency_without_loss`) -> suppressed in default calm history
        {
            "ts": iso,
            "type": "insight",
            "code": "latency_without_loss",
            "severity": "note",
            "detail": {"spikes": 2},
        },
        # Actionable non-security connectivity insight (`loss_observed`) -> retained under `network`, zero `code · sev`
        {
            "ts": iso,
            "type": "insight",
            "code": "loss_observed",
            "severity": "warn",
            "detail": {"bursts": 2, "target": "wan"},
        },
        # True security insight (`evil_twin`) -> bucketed under `security`
        {
            "ts": iso,
            "type": "insight",
            "code": "evil_twin",
            "severity": "critical",
            "detail": {"ssid": "Home-5G", "bssid": "11:22:33:44:55:66"},
        },
        # FamiliarityStore emits `"first_time"` (NOT `"new"`)
        {
            "ts": iso,
            "type": "lan_host_seen",
            "ip": "192.168.1.50",
            "mac": "aa:bb:cc:11:22:33",
            "vendor": "Apple",
            "familiarity": "first_time",
        },
    ]
    events_file.write_text("\n".join(json.dumps(e) for e in raw_events) + "\n", encoding="utf-8")

    res = history_log.query_history(
        since_s=3600.0,
        category="all",
        outage_store=ostore,
        logs_dirs=[logs_dir],
        familiarity_path=tmp_path / "no-fam.json",
        now=now_dt,
    )
    entries = res["entries"]
    titles = [e["title"] for e in entries]
    assert any("New LAN" in ttl or "First-time" in ttl or "新局域网" in ttl or "首次" in ttl for ttl in titles), (
        f"Expected first-time title in {titles}"
    )

    assert len([e for e in entries if e["event_type"] == "latency_spike"]) == 0, (
        "Default calm history timeline must suppress raw single-ping latency_spike flood"
    )
    res_with_spikes = history_log.query_history(
        since_s=3600.0,
        category="all",
        outage_store=ostore,
        logs_dirs=[logs_dir],
        familiarity_path=tmp_path / "no-fam.json",
        now=now_dt,
        include_spikes=True,
    )
    assert len([e for e in res_with_spikes["entries"] if e["event_type"] == "latency_spike"]) == 2

    insight_entries = [e for e in entries if e["event_type"] == "insight"]
    lat_insight = next(e for e in insight_entries if e["category"] == "network")
    sec_insight = next(e for e in insight_entries if e["category"] == "security")
    assert "· note" not in lat_insight["summary"]
    assert "· warn" not in lat_insight["summary"]
    assert sec_insight["severity"] == "critical"

    lan_entry = next(e for e in entries if e["event_type"] == "lan_host_seen")
    assert "`diting " not in str(lan_entry.get("todo") or "")


def test_checkup_known_camera_distinction_and_gateway_findings_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fam_file = tmp_path / "diting-familiarity.json"
    monkeypatch.setenv("DITING_FAMILIARITY_STORE", str(fam_file))
    fam = FamiliarityStore(fam_file)
    fam.observe_seen("lan:aa:bb:cc:dd:ee:01", "lan", datetime.now(timezone.utc))
    fam.set_trust_state("lan:aa:bb:cc:dd:ee:01", "confirmed")
    fam.flush()

    now_lan = datetime.now(timezone.utc)
    host = LANHost(
        ip="192.168.124.9",
        mac="aa:bb:cc:dd:ee:01",
        vendor="Hikvision",
        hostname="hik-cam-1",
        bonjour_name=None,
        bonjour_services=(),
        first_seen=now_lan,
        last_seen=now_lan,
        is_gateway=False,
        is_self=False,
        is_randomised_mac=False,
    )

    async def fake_port_probe(ip: str, ports=None, timeout: float = 0.6):
        return (554, 8000)

    async def fake_banners(ip: str, open_ports, timeout: float = 0.8):
        return ("RTSP/1.0 200 OK (Hikvision)", None)

    rep = asyncio.run(
        camera_checkup.run_room_checkup(
            lan_hosts=[host],
            wifi_aps=[],
            onvif_devices=[],
            ble_devices=[],
            include_ports=True,
            include_wifi=False,
            include_ble=False,
            include_gateway=False,
            port_prober=fake_port_probe,
            banner_prober=fake_banners,
        )
    )

    assert len(rep.lan_findings) == 1
    assert rep.lan_findings[0].known_device is True
    assert rep.verdict == "clear", "Confirmed own household camera must not trigger alarmist 'findings' verdict"
    payload = camera_checkup.report_to_dict(rep)
    assert payload["known_cameras_count"] == 1

    # Gateway audit emits structured plain-language findings_detail for exposed Telnet port 23
    gw_res = gateway_audit.GatewayAuditReport(
        gateway_ip="192.168.124.1",
        verdict="findings",
        risky_ports=(23,),
        findings=("risky gateway ports open: 23 (Telnet)",),
    )
    gw_dict = gateway_audit.gateway_audit_to_dict(gw_res)
    assert gw_dict is not None
    assert len(gw_dict["findings_detail"]) == 1
    det = gw_dict["findings_detail"][0]
    assert "23" in det["title"]
    assert det["why"]
    assert det["remediation"]


def test_daemon_uninstall_keep_running_and_i18n_apple_languages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(agents_dir))
    plist_file = agents_dir / "dev.ccy.diting.daemon.plist"
    mb_plist = agents_dir / "dev.ccy.diting.menubar.plist"
    plist_file.write_text("<plist/>", encoding="utf-8")
    mb_plist.write_text("<plist/>", encoding="utf-8")

    with (
        patch.object(daemon, "_run_launchctl", return_value=(0, "")),
        patch.object(daemon, "stop_daemon") as mock_stop,
        patch.object(daemon, "is_daemon_running", return_value=(True, {"pid": 12345})),
    ):
        res = daemon.uninstall_launch_agent(
            root=tmp_path,
            unload_with_launchctl=True,
            stop_running=False,
        )
    mock_stop.assert_not_called()
    assert not plist_file.exists()
    assert res["uninstalled"] is True

    # `detect_default_lang` respects explicit env before macOS AppleLanguages fallback
    assert i18n.detect_default_lang({"DITING_LANG": "zh"}) == "zh"
    assert i18n.detect_default_lang({"LANG": "en_US.UTF-8"}) == "en"

    # Watchdog respects NotificationPrefsStore (`desktop_banners=False` suppresses daemon banner spam)
    fired: list[str] = []

    async def fake_notifier(*, title: str, message: str) -> None:
        fired.append(message)

    prefs_store = notify_prefs.NotificationPrefsStore(path=tmp_path / "calm-notify.json")
    clock = _watchdog.SilenceClock(60.0)
    asyncio.run(
        _watchdog.maybe_notify(
            {"type": "latency_spike", "target": "gateway", "rtt_ms": 120.0, "baseline_ms": 5.0},
            target="gateway",
            config=_watchdog.WatchdogConfig(),
            clock=clock,
            notifier=fake_notifier,
            prefs=prefs_store,
        )
    )
    assert fired == []

    # ThreatEngine ignores incomplete/zero MAC ARP observations and enforces >=3 network epochs for follows_you
    eng = threats.ThreatEngine()
    eng.observe({"type": "lan_host_seen", "ip": "192.168.1.1", "mac": "00:00:00:00:00:00"})
    assert eng.collect(datetime.now(timezone.utc)) == []


def test_calm_ux_gate_passes_on_repo_and_catches_mutations() -> None:
    gate = _load_calm_ux_script()
    assert gate.run_all_checks() == []

    # Mutation sanity: deliberately inject banned plumbing / ALL-CAPS / Capsule tokens and verify red!
    mutated_swift = """
    // MARK: - Main Popover View
    struct MenuBarPopoverView {
        var body: some View {
            Text("pid 88475")
            Text("ch: abc")
            tr("ALL CLEAR", "未见异常")
            Capsule()
        }
    }
    """
    errs = gate.check_menubar_swift(mutated_swift, path_label="MutatedPopover.swift")
    assert len(errs) >= 4
