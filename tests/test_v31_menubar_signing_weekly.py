"""v3.1 tests & regression guards:
1. 7x24 weekly network & newcomer device insights (`weekly_report.py`, `diting report`).
2. JSON mobile pairing CLI (`diting companion pair --json` / `unpair --json`) &
   Swift `buildDitingPairingURI` wire parity with `decode_pairing()`.
3. Daemon 60s-cached `weekly_summary` in `daemon-status.json` & additive v4
   `desktop_status.weekly_summary`.
4. TUI `WeeklyReportScreen` modal (`w` / `W`).
5. Direction A Developer ID identity resolution (`resolve_sign_id.py`), Apple
   notarization & CloudKit `-1005` transient staple retry (`notarize_macos.py`),
   Hardened Runtime entitlements, and SwiftUI Menu Bar Popover contracts.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import time
from urllib.parse import quote

import pytest

from diting import cli, i18n
from diting.companion.protocol.events_schema import validate_event
from diting.companion.protocol.pairing import (
    PairingPayload,
    decode_pairing,
    encode_key,
    encode_pairing,
)
from diting.companion.runtime import build_desktop_status_payload
from diting.outage_log import OutageRecord, OutageStore
from diting.weekly_report import (
    WeeklySummaryCache,
    build_weekly_report,
    compact_weekly_summary,
    render_weekly_report_markdown,
    render_weekly_report_text,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- 1. 7x24 Weekly Report & Insights ----------


def test_weekly_report_clean_baseline(tmp_path: Path) -> None:
    now = datetime(2026, 12, 30, 16, 0, tzinfo=timezone(timedelta(hours=8)))
    store = OutageStore(tmp_path / "outages.jsonl")
    report = build_weekly_report(
        days=7.0,
        now=now,
        outage_store=store,
        familiarity_path=tmp_path / "missing-familiarity.json",
        logs_dirs=[tmp_path / "empty-logs"],
    )
    assert report["score"] == 100
    assert report["grade"] == "A"
    assert report["uptime_pct"] == 100.0
    assert report["outage_count"] == 0
    assert report["dominant_fault"] == "none"
    assert report["peak_issue_window"] is None
    assert len(report["daily_buckets"]) == 7
    assert report["sparkline"] == "███████"
    assert report["devices"]["unconfirmed_lan_count"] == 0


def test_weekly_report_fault_attribution_jitter_clustering_and_dwell(
    tmp_path: Path,
) -> None:
    tz = timezone(timedelta(hours=8))
    now = datetime(2026, 12, 30, 18, 0, tzinfo=tz)
    store = OutageStore(tmp_path / "outages.jsonl")

    # Two WAN ISP drops (120s + 60s) around 14:xx and one brief Wi-Fi roam drop (10s).
    store.append(
        OutageRecord(
            started_at=(now - timedelta(days=1, hours=4)).isoformat(),  # 14:00
            ended_at=(now - timedelta(days=1, hours=4) + timedelta(seconds=120)).isoformat(),
            duration_s=120.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
            ssid="OfficeNet",
        )
    )
    store.append(
        OutageRecord(
            started_at=(now - timedelta(hours=3)).isoformat(),  # 15:00
            ended_at=(now - timedelta(hours=3) + timedelta(seconds=60)).isoformat(),
            duration_s=60.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=85.0,
            ssid="OfficeNet",
        )
    )
    store.append(
        OutageRecord(
            started_at=(now - timedelta(days=2, hours=8)).isoformat(),  # 10:00
            ended_at=(now - timedelta(days=2, hours=8) + timedelta(seconds=10)).isoformat(),
            duration_s=10.0,
            target="wifi",
            cause="disassociated",
            peak_loss_pct=100.0,
            ssid="OfficeNet",
        )
    )

    # Clustered latency spikes + loss bursts in 14:00-16:00 local time.
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    log_file = logs_dir / "daemon-events.jsonl"
    events = []
    for idx in range(5):
        ts = (now - timedelta(hours=3, minutes=idx * 5)).isoformat()  # 14:40..15:00
        events.append({"ts": ts, "type": "latency_spike", "target": "wan", "target_ip": "1.1.1.1", "rtt_ms": 220.0, "loss_pct": 0.0})
    events.append({
        "ts": (now - timedelta(hours=4)).isoformat(),  # 14:00
        "type": "loss_burst",
        "target": "wan",
        "target_ip": "1.1.1.1",
        "loss_pct": 40.0,
        "lost_in_window": 4,
    })
    events.append({
        "ts": (now - timedelta(hours=2)).isoformat(),
        "type": "roam",
        "previous_bssid": "aa:bb:cc:dd:ee:01",
        "new_bssid": "aa:bb:cc:dd:ee:02",
        "previous_channel": 36,
        "new_channel": 149,
    })
    log_file.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    # FamiliarityStore with 1 confirmed Mac, 1 suspicious lingering newcomer LAN host,
    # 1 unconfirmed LAN host, and 1 coarse vendor group (must be excluded).
    fam_path = tmp_path / "familiarity.json"
    fam_doc = {
        "version": 1,
        "records": {
            "lan:aa:bb:cc:00:11:22": {
                "kind": "lan",
                "first_seen_ever": (now - timedelta(days=20)).isoformat(),
                "last_seen": (now - timedelta(minutes=5)).isoformat(),
                "total_sightings": 120,
                "days": ["2026-12-28", "2026-12-29", "2026-12-30"],
                "dwell_ewma_s": 7200.0,
                "trusted": True,
                "trust_state": "confirmed",
                "alias": "My Mac mini",
            },
            "lan:00:11:22:33:44:55": {
                "kind": "lan",
                "first_seen_ever": (now - timedelta(days=2)).isoformat(),
                "last_seen": (now - timedelta(minutes=10)).isoformat(),
                "total_sightings": 18,
                "days": ["2026-12-28", "2026-12-29", "2026-12-30"],
                "dwell_ewma_s": 5400.0,
                "trust_state": "suspicious",
                "alias": "Unknown Camera Box",
            },
            "lan:66:77:88:99:aa:bb": {
                "kind": "lan",
                "first_seen_ever": (now - timedelta(hours=6)).isoformat(),
                "last_seen": (now - timedelta(minutes=2)).isoformat(),
                "total_sightings": 3,
                "days": ["2026-12-30"],
                "dwell_ewma_s": 900.0,
            },
            "ble:vg:Xiaomi": {
                "kind": "ble",
                "first_seen_ever": (now - timedelta(hours=2)).isoformat(),
                "last_seen": (now - timedelta(minutes=1)).isoformat(),
                "total_sightings": 50,
                "days": ["2026-12-29", "2026-12-30"],
            },
        },
    }
    fam_path.write_text(json.dumps(fam_doc), encoding="utf-8")

    report = build_weekly_report(
        days=7.0,
        now=now,
        outage_store=store,
        familiarity_path=fam_path,
        logs_dirs=[logs_dir],
    )
    assert report["outage_count"] == 3
    assert report["dominant_fault"] == "wan"
    assert report["attribution"]["wan"]["count"] == 2
    assert report["attribution"]["wan"]["downtime_s"] == 180.0
    assert report["attribution"]["wifi"]["count"] == 1
    assert report["telemetry"]["latency_spikes"] == 5
    assert report["telemetry"]["roams"] == 1
    assert report["peak_issue_window"] == "14:00-16:00"
    assert 60 <= report["score"] < 100

    devs = report["devices"]
    assert devs["new_lan_count"] == 2
    assert devs["unconfirmed_lan_count"] == 2
    assert len(devs["top_unconfirmed"]) == 2
    assert devs["top_unconfirmed"][0]["alias"] == "Unknown Camera Box"
    assert devs["top_unconfirmed"][0]["trust_state"] == "suspicious"
    assert devs["top_unconfirmed"][0]["days_seen"] == 3

    # Compact summary + protocol v4 `desktop_status` schema validation.
    compact = compact_weekly_summary(report)
    status_ev = build_desktop_status_payload(
        online=True,
        link_state="associated",
        scene="office",
        lan_count=3,
        ble_count=10,
        camera_enabled=False,
        weekly_summary=compact,
        now=now,
    )
    validate_event(status_ev)
    assert status_ev["weekly_summary"]["peak_issue_window"] == "14:00-16:00"

    # EN & ZH text/markdown rendering parity.
    en_txt = render_weekly_report_text(report)
    en_md = render_weekly_report_markdown(report)
    assert "14:00-16:00" in en_txt
    assert "Unknown Camera Box" in en_md

    prev_lang = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        zh_txt = render_weekly_report_text(report)
        zh_md = render_weekly_report_markdown(report)
        assert "网络周报" in zh_txt
        assert "高频抖动时段：14:00-16:00" in zh_txt
        assert "驻留未确认设备排行" in zh_md
    finally:
        i18n.set_lang(prev_lang)


def test_weekly_summary_cache_ttl(tmp_path: Path) -> None:
    clock = [100.0]
    cache = WeeklySummaryCache(ttl_s=60.0, monotonic=lambda: clock[0])
    store = OutageStore(tmp_path / "outages.jsonl")
    first = cache.get(
        outage_store=store,
        familiarity_path=tmp_path / "fam.json",
        logs_dirs=[],
    )
    assert first["outage_count"] == 0

    now = datetime.now().astimezone()
    store.append(
        OutageRecord(
            started_at=(now - timedelta(seconds=30)).isoformat(),
            ended_at=now.isoformat(),
            duration_s=30.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
        )
    )
    # Within 60s TTL -> returns cached snapshot.
    clock[0] = 130.0
    still_cached = cache.get(
        outage_store=store,
        familiarity_path=tmp_path / "fam.json",
        logs_dirs=[],
    )
    assert still_cached["outage_count"] == 0

    # Past 60s TTL -> recomputes from disk.
    clock[0] = 165.0
    refreshed = cache.get(
        outage_store=store,
        familiarity_path=tmp_path / "fam.json",
        logs_dirs=[],
    )
    assert refreshed["outage_count"] == 1


# ---------- 2. CLI `diting report` & `companion pair/unpair --json` ----------


@pytest.mark.parametrize("bad_days", ["0", "-3", "nan", "inf", "50000", "abc"])
def test_cli_report_rejects_invalid_days_fail_closed(
    bad_days: str, capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli._run_report(["--days", bad_days, "--json"])
    assert exc.value.code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == 2


def test_cli_report_json_and_markdown_modes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli._run_report(["--days", "7", "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["days"] == 7.0
    assert doc["grade"] in ("A", "B", "C", "D", "F")
    assert "attribution" in doc and "devices" in doc

    cli._run_report(["--days", "7", "--markdown"])
    md_out = capsys.readouterr().out
    assert md_out.startswith("# ")

    with pytest.raises(SystemExit) as exc:
        cli._run_report(["--json", "--markdown"])
    assert exc.value.code == 2
    capsys.readouterr()


def test_companion_pair_and_unpair_json_and_swift_uri_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    state_file = tmp_path / "diting-companion.json"
    monkeypatch.setenv("DITING_COMPANION_STATE", str(state_file))
    monkeypatch.setattr(
        "diting.companion.runtime.delete_remote_channel",
        lambda _st: True,
    )

    cli._run_companion(["pair", "--relay", "https://diting-relay.ccy.dev", "--json"])
    paired = json.loads(capsys.readouterr().out)
    assert paired["paired"] is True
    assert paired["replaced"] is False
    assert paired["relay_url"] == "https://diting-relay.ccy.dev"
    decoded = decode_pairing(paired["qr_uri"])
    assert decoded.channel == paired["channel"]
    assert decoded.relay_url == "https://diting-relay.ccy.dev"

    # Verify Swift's `buildDitingPairingURI` percent-encoding formula matches
    # Python's `encode_pairing` byte-for-byte.
    key_b64 = encode_key(b"\x11" * 32)
    sample = PairingPayload(
        version=4,
        channel="chan_AbC-123~xyz",
        key_b64=key_b64,
        relay_url="https://diting-relay.ccy.dev:8443/sub",
        fingerprint="sha256:abcdef0123",
    )
    py_uri = encode_pairing(sample)
    safe_chars = "-._~"
    swift_formula_uri = (
        f"diting-pair://v{sample.version}/{quote(sample.channel, safe=safe_chars)}"
        f"?k={quote(sample.key_b64, safe=safe_chars)}"
        f"&relay={quote(sample.relay_url, safe=safe_chars)}"
        f"&fp={quote(sample.fingerprint or '', safe=safe_chars)}"
    )
    assert swift_formula_uri == py_uri
    assert decode_pairing(swift_formula_uri) == sample

    cli._run_companion(["unpair", "--json"])
    unpaired = json.loads(capsys.readouterr().out)
    assert unpaired == {"paired": False, "removed": True}
    assert not state_file.exists()


# ---------- 3. Daemon `weekly_summary` & TUI `WeeklyReportScreen` ----------


def test_daemon_writes_weekly_summary_to_status_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from diting import daemon
    from diting.models import Connection

    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DITING_COMPANION", "0")
    monkeypatch.setenv("DITING_LAUNCH_AGENTS_DIR", str(tmp_path / "LaunchAgents"))
    monkeypatch.setattr("diting._helper.find_helper", lambda: None)

    class _StubBackend:
        def get_connection(self):
            return Connection(
                interface="en0",
                ssid="OfficeWiFi",
                bssid="aa:bb:cc:dd:ee:ff",
                rssi_dbm=-50,
                noise_dbm=-92,
                channel=36,
                router_ip="192.168.1.1",
            )

        def get_scan_results(self):
            return []

    asyncio.run(
        daemon.run_daemon_async(
            scene="office",
            lan_active_probe=False,
            lan_upnp_fetch=False,
            duration_s=0.15,
            root=tmp_path,
            backend=_StubBackend(),
        )
    )
    st = daemon.read_daemon_status(tmp_path)
    assert "weekly_summary" in st
    assert st["weekly_summary"]["grade"] in ("A", "B", "C", "D", "F")
    assert isinstance(st["weekly_summary"]["daily_scores"], list)


def test_tui_weekly_report_modal_opens_and_closes() -> None:
    from diting.models import Connection
    from diting.network import NetworkInventory
    from diting.tui.app import DitingApp
    from diting.tui.info_modals import WeeklyReportScreen

    class _Backend:
        def get_connection(self):
            return Connection(interface="en0", ssid="LabNet", bssid="11:22:33:44:55:66", rssi_dbm=-55)

        def get_scan_results(self):
            return []

    async def _exercise() -> None:
        app = DitingApp(
            _Backend(),
            NetworkInventory(),
            enable_lan=False,
            enable_mdns=False,
        )
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.press("w")
            await pilot.pause()
            assert isinstance(app.screen, WeeklyReportScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, WeeklyReportScreen)

    asyncio.run(_exercise())


# ---------- 4. Direction A Signing, Notarization & Menu Bar Contracts ----------


def test_resolve_sign_id_auto_detects_dev_id_and_honors_adhoc_fallbacks() -> None:
    mod = _load_script_module("resolve_sign_id", "scripts/resolve_sign_id.py")
    keychain_sample = """
  1) AAAA "Apple Development: user@example.com (TEAM000001)"
  2) BBBB "Developer ID Application: First Org (TEAM111111)"
  3) CCCC "Developer ID Application: Chaoyi Chen (2337SY8FRT)"
     3 valid identities found
"""
    # Matches installed app team when present.
    sign_id, source = mod.resolve_sign_id({}, keychain_sample, installed_team="2337SY8FRT")
    assert source == "auto"
    assert sign_id == "Developer ID Application: Chaoyi Chen (2337SY8FRT)"

    # Explicit opt-out forces ad-hoc.
    assert mod.resolve_sign_id({"DITING_ALLOW_ADHOC": "1"}, keychain_sample) == ("", "adhoc-explicit")
    assert mod.resolve_sign_id({"DITING_CODESIGN_IDENTITY": "-"}, keychain_sample) == ("", "adhoc-explicit")

    # CI without explicit identity defaults to ad-hoc.
    assert mod.resolve_sign_id({"CI": "true"}, keychain_sample) == ("", "ci-adhoc")

    # Explicit identity wins even in CI.
    assert mod.resolve_sign_id(
        {"CI": "true", "DITING_CODESIGN_IDENTITY": "Developer ID Application: Chaoyi Chen (2337SY8FRT)"},
        "",
    ) == ("Developer ID Application: Chaoyi Chen (2337SY8FRT)", "env")


def test_notarize_macos_retries_only_transient_cloudkit_drop_and_validates(
    tmp_path: Path,
) -> None:
    mod = _load_script_module("notarize_macos", "scripts/notarize_macos.py")
    archive = tmp_path / "diting.zip"
    archive.write_bytes(b"zip")
    bundle = tmp_path / "diting.app"
    bundle.mkdir()

    # Missing credentials fail closed.
    with pytest.raises(ValueError, match="incomplete"):
        mod.notarize(archive, bundle, {})

    calls: list[list[str]] = []
    sleeps: list[float] = []

    def _fake_run(argv, **_kwargs):
        calls.append(list(argv))
        if argv[:3] == ["xcrun", "notarytool", "submit"]:
            return subprocess.CompletedProcess(argv, 0, stdout='{"status": "Accepted"}', stderr="")
        if argv[:3] == ["xcrun", "stapler", "staple"]:
            # First staple drops with transient -1005; second succeeds.
            staple_calls = sum(1 for c in calls if c[:3] == ["xcrun", "stapler", "staple"])
            if staple_calls == 1:
                return subprocess.CompletedProcess(
                    argv, 68, stdout="", stderr="CloudKit NSURLErrorDomain Code=-1005",
                )
            return subprocess.CompletedProcess(argv, 0, stdout="The staple and validate action worked!", stderr="")
        if argv[:3] == ["xcrun", "stapler", "validate"]:
            return subprocess.CompletedProcess(argv, 0, stdout="validated", stderr="")
        raise AssertionError(f"unexpected command: {argv}")

    mod.notarize(
        archive,
        bundle,
        {"DITING_NOTARY_PROFILE": "diting-notary"},
        run=_fake_run,
        pause=sleeps.append,
    )
    assert sleeps == [2.0]
    assert [c[1] for c in calls] == ["notarytool", "stapler", "stapler", "stapler"]

    # Permanent exit 68 (without -1005) must fail immediately without retry.
    perm_calls = 0

    def _perm_fail_run(argv, **_kwargs):
        nonlocal perm_calls
        if argv[:3] == ["xcrun", "notarytool", "submit"]:
            return subprocess.CompletedProcess(argv, 0, stdout='{"status": "Accepted"}', stderr="")
        perm_calls += 1
        return subprocess.CompletedProcess(argv, 68, stdout="", stderr="permanent ticket error")

    with pytest.raises(ValueError, match="Could not staple"):
        mod.notarize(
            archive,
            bundle,
            {"DITING_NOTARY_PROFILE": "diting-notary"},
            run=_perm_fail_run,
            pause=lambda _: None,
        )
    assert perm_calls == 1


def test_hardened_runtime_entitlements_and_menubar_popover_contracts() -> None:
    app_ent = plistlib.loads((REPO_ROOT / "helper/diting.entitlements").read_bytes())
    assert app_ent["com.apple.security.personal-information.location"] is True
    assert app_ent["com.apple.security.device.bluetooth"] is True
    assert app_ent["com.apple.security.device.camera"] is True
    assert app_ent["com.apple.security.automation.apple-events"] is True

    py_ent = plistlib.loads((REPO_ROOT / "scripts/pyinstaller.entitlements").read_bytes())
    assert py_ent["com.apple.security.cs.allow-unsigned-executable-memory"] is True
    assert py_ent["com.apple.security.cs.disable-library-validation"] is True

    ctrl = (REPO_ROOT / "helper/Sources/diting-tianer/MenuBarController.swift").read_text(encoding="utf-8")
    popover = (REPO_ROOT / "helper/Sources/diting-tianer/MenuBarPopoverView.swift").read_text(encoding="utf-8")

    assert 'statusItem.autosaveName = "diting.statusItem"' in ctrl
    assert "let scale: CGFloat = 22.5 / 72.0" in ctrl
    assert "popover.animates = false" in ctrl
    assert '["companion", "pair", "--json"]' in ctrl
    assert '["companion", "unpair", "--json"]' in ctrl
    assert '["report", "--markdown"]' in ctrl
    assert "CIFilter.qrCodeGenerator()" in popover
    assert "buildDitingPairingURI(" in popover
    assert "dailyStabilityBars(" in popover


@pytest.mark.parametrize("hold_on_exit", [False, True])
@pytest.mark.parametrize("zh", [False, True])
def test_menubar_terminal_command_launcher_executes_cleanly_under_posix_sh(
    tmp_path: Path,
    hold_on_exit: bool,
    zh: bool,
) -> None:
    """Regression guard for `/Users/.../.diting/launch-*.command: line 4: exec: DITING_LANG=en: not found`.

    POSIX `/bin/sh` does NOT parse `VAR=value` assignments after `exec`; `DITING_LANG`
    must be exported prior to `exec '/path/to/diting'` so both `Open TUI` (`holdOnExit=false`)
    and `Run Checkup` (`holdOnExit=true`) succeed even when paths contain spaces/apostrophes.
    """
    ctrl = (REPO_ROOT / "helper/Sources/diting-tianer/MenuBarController.swift").read_text(encoding="utf-8")
    assert r"export DITING_LANG=\(langVal)" in ctrl
    assert "let langPrefix =" not in ctrl

    # Class-wide sweep across Swift, shell scripts, and installer: forbid `exec VAR=val`.
    bad_exec_re = re.compile(r"\bexec\s+[A-Za-z_][A-Za-z0-9_]*=")
    scan_paths = [
        REPO_ROOT / "install.sh",
        *sorted((REPO_ROOT / "helper/Sources").rglob("*.swift")),
        *sorted((REPO_ROOT / "scripts").glob("*.sh")),
    ]
    for path in scan_paths:
        text = path.read_text(encoding="utf-8")
        assert not bad_exec_re.search(text), f"forbidden `exec VAR=val` found in {path}"

    # Execute the exact `.command` shell template generated by `MenuBarController.launchInTerminal`
    # against a real stub `diting` binary inside a directory with spaces and an apostrophe.
    bin_dir = tmp_path / "App Support's Bin"
    bin_dir.mkdir(parents=True)
    out_json = tmp_path / "invoked.json"
    fake_cli = bin_dir / "diting"
    fake_cli.write_text(
        "#!/bin/sh\n"
        f"printf '{{\"lang\":\"%s\",\"arg1\":\"%s\"}}\\n' \"$DITING_LANG\" \"$1\" > '{out_json}'\n",
        encoding="utf-8",
    )
    fake_cli.chmod(0o755)

    def _sh_single_quote(val: str) -> str:
        return "'" + val.replace("'", "'\\''") + "'"

    subargs = ["checkup"] if hold_on_exit else []
    lang_val = "zh" if zh else "en"
    cmd_line = " ".join(_sh_single_quote(x) for x in [str(fake_cli), *subargs])
    script = f"#!/bin/sh\nrm -f \"$0\"\nclear\nexport DITING_LANG={lang_val}\n"
    if hold_on_exit:
        prompt = "[按回车键关闭窗口]" if zh else "[Press Return to close]"
        script += f"{cmd_line}\nprintf '\\n{prompt}\\n'\nread -r _\n"
    else:
        script += f"exec {cmd_line}\n"

    cmd_file = tmp_path / "launch-test.command"
    cmd_file.write_text(script, encoding="utf-8")
    cmd_file.chmod(0o700)

    env = dict(os.environ)
    env["TERM"] = "xterm-256color"
    res = subprocess.run(
        ["/bin/sh", str(cmd_file)],
        input="\n" if hold_on_exit else None,
        text=True,
        capture_output=True,
        env=env,
        timeout=5,
    )
    assert res.returncode == 0, f"stderr={res.stderr!r}"
    assert not cmd_file.exists(), ".command launcher must self-clean via rm -f $0"
    recorded = json.loads(out_json.read_text(encoding="utf-8"))
    assert recorded["lang"] == lang_val
    assert recorded["arg1"] == ("checkup" if hold_on_exit else "")


def test_weekly_report_preserves_explicit_now_timezone_under_utc_host(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard: `TZ=UTC` CI hosts must preserve `now.tzinfo` instead of shifting hours by -8h."""
    prev_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    try:
        test_weekly_report_fault_attribution_jitter_clustering_and_dwell(tmp_path)
    finally:
        if prev_tz is None:
            monkeypatch.delenv("TZ", raising=False)
        else:
            monkeypatch.setenv("TZ", prev_tz)
        if hasattr(time, "tzset"):
            time.tzset()


def test_tui_desktop_status_forwards_gateway_and_wan_rtt_ms_and_no_median_ms_attr_drift() -> None:
    """Round 3 P2 regression + class-wide AST guard: standalone `DitingApp._maybe_offer_tui_desktop_status`
    must read `LatencyAggregate.rtt_ms` (never non-existent `median_ms`), and no module under `src/diting/`
    may reference `.median_ms` or `getattr(..., "median_ms", ...)`."""
    import ast
    from diting.companion.runtime import DesktopStatusThrottle
    from diting.latency import LatencyAggregate
    from diting.models import Connection
    from diting.tui.app import DitingApp
    from diting.weekly_report import WeeklySummaryCache

    offenders: list[str] = []
    for py_file in sorted((REPO_ROOT / "src/diting").rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "median_ms":
                offenders.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value == "median_ms"
            ):
                offenders.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
    assert not offenders, f"non-existent `median_ms` referenced in: {offenders}"

    offered: list[dict] = []

    class _FakeSink:
        camera_enabled = False

        def offer_silent(self, payload: dict) -> bool:
            offered.append(payload)
            return True

    app = DitingApp.__new__(DitingApp)
    app._companion_sink = _FakeSink()
    app._daemon_active = False
    app._desktop_status_throttle = DesktopStatusThrottle()
    app._weekly_summary_cache = WeeklySummaryCache(ttl_s=60.0)
    app._weekly_summary_cache._cached = {"days": 7.0, "score": 98, "grade": "A"}
    app._weekly_summary_cache._expires_at = time.monotonic() + 60.0
    app._latest_connection = Connection(
        ssid="StudioWiFi",
        bssid="aa:bb:cc:dd:ee:ff",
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
        timestamp=datetime.now(timezone.utc),
    )
    app._latest_lan = None
    app._latest_ble = ()
    app._scene = "home"
    app._outage_tracker = None
    app._latency_gw_agg = LatencyAggregate(
        target="gateway",
        target_ip="192.168.1.1",
        rtt_ms=3.4,
        loss_pct=0.0,
        jitter_ms=0.5,
        sample_count=5,
    )
    app._latency_wan_agg = LatencyAggregate(
        target="wan",
        target_ip="223.5.5.5",
        rtt_ms=18.9,
        loss_pct=0.0,
        jitter_ms=1.2,
        sample_count=5,
    )

    app._maybe_offer_tui_desktop_status(app._companion_sink)
    assert len(offered) == 1
    assert offered[0]["gateway_rtt_ms"] == pytest.approx(3.4)
    assert offered[0]["wan_rtt_ms"] == pytest.approx(18.9)

