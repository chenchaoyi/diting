"""Regression & performance tests for Wave 1 startup, sensing, analysis & TUI optimizations."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from diting import i18n
from diting.analysis.aggregators import analyze
from diting.analysis.anonymize import Anonymizer
from diting.analysis.parsing import parse_jsonl
from diting.ble import BLEDevice, BLEPoller, merge_for_display
from diting.camera_checkup import run_room_checkup
from diting.gateway_audit import GatewayAuditReport
from diting.lan import LANHost
from diting.models import ScanResult


def test_cli_import_is_lazy_and_avoids_heavy_modules():
    """Importing ``diting.cli`` must not eagerly drag in zeroconf, yaml, rich, or asyncio."""
    code = (
        "import sys; from diting.cli import main; "
        "heavy = [m for m in ('zeroconf', 'yaml', 'rich', 'asyncio', 'nacl', 'textual') if m in sys.modules]; "
        "print(','.join(heavy))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, check=True, timeout=10,
    )
    assert proc.stdout.strip() == ""


def test_cli_lazy_monkeypatch_propagates_to_submodules(monkeypatch):
    """Monkeypatching ``diting.cli.<symbol>`` propagates into the owning submodule."""
    from diting import cli
    from diting.cli import sensors_cmd

    called: list[list[str]] = []

    def _fake_status(rest: list[str]) -> None:
        called.append(list(rest))

    monkeypatch.setattr(cli, "_run_status", _fake_status)
    assert sensors_cmd._run_status is _fake_status
    monkeypatch.setattr(sys, "argv", ["diting", "status", "--json"])
    cli._dispatch()
    assert called == [["--json"]]


def test_version_lazy_getattr():
    import diting
    assert isinstance(diting.__version__, str) and len(diting.__version__) > 0


def test_i18n_cell_len_and_fit_cells_ascii_and_cjk():
    assert i18n.cell_len("hello") == 5
    assert i18n.cell_len("书房") == 4
    assert i18n.fit_cells("Device Information", 16, ellipsis=True) == "Device Informat…"
    assert i18n.fit_cells("1F-书房测试名称", 10, ellipsis=True).endswith("…")
    assert i18n.cell_len(i18n.fit_cells("1F-书房测试名称", 10, ellipsis=True)) == 10


def test_ble_merge_for_display_linear_clusters_by_rssi_window():
    now = datetime.now(timezone.utc)
    # Three unnamed Apple devices within 8 dB of each other should collapse into one cluster,
    # while a distant -90 dBm device stays separate.
    devs = [
        BLEDevice(
            identifier="id-1", name=None, rssi_dbm=-50, vendor_id=76,
            vendor="Apple, Inc.", services=(), is_connectable=False,
            ad_count=1, first_seen=now, last_seen=now,
        ),
        BLEDevice(
            identifier="id-2", name=None, rssi_dbm=-55, vendor_id=76,
            vendor="Apple, Inc.", services=(), is_connectable=False,
            ad_count=1, first_seen=now, last_seen=now,
        ),
        BLEDevice(
            identifier="id-3", name=None, rssi_dbm=-58, vendor_id=76,
            vendor="Apple, Inc.", services=(), is_connectable=False,
            ad_count=1, first_seen=now, last_seen=now,
        ),
        BLEDevice(
            identifier="id-4", name=None, rssi_dbm=-90, vendor_id=76,
            vendor="Apple, Inc.", services=(), is_connectable=False,
            ad_count=1, first_seen=now, last_seen=now,
        ),
    ]
    merged = merge_for_display(devs, rssi_window_db=8)
    assert len(merged) == 2
    assert merged[0].rssi_dbm == -50
    assert merged[1].rssi_dbm == -90


def test_ble_poller_reaps_subprocess_on_cancel():
    """Cancelling BLEPoller.events() awaits proc.wait() so no zombie helper remains."""
    waited = False
    terminated = False

    class _FakeStdout:
        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(60)
            raise StopAsyncIteration

    class _FakeProc:
        def __init__(self):
            self.stdout = _FakeStdout()
            self.returncode = None

        def terminate(self):
            nonlocal terminated
            terminated = True

        async def wait(self):
            nonlocal waited
            waited = True
            self.returncode = -15
            return -15

    async def _run():
        proc = _FakeProc()

        async def _spawn():
            return proc

        poller = BLEPoller("/fake/helper", _spawn=_spawn, vendors={}, ouis={}, member_uuids={})
        gen = poller.events()
        await asyncio.wait_for(gen.__anext__(), timeout=2.0)
        await gen.aclose()

    asyncio.run(_run())
    assert terminated is True
    assert waited is True


def test_run_room_checkup_overlaps_gateway_audit_with_lan():
    """Gateway audit runs concurrently inside the primary gather when gateway IP is known."""
    now = datetime.now(timezone.utc)
    gw = LANHost(
        mac="aa:bb:cc:11:22:33", ip="192.168.1.1", vendor="TP-Link",
        hostname="router.local", bonjour_name=None, bonjour_services=(),
        first_seen=now, last_seen=now, is_gateway=True, is_self=False,
        is_randomised_mac=False,
    )
    called_gw: list[str | None] = []

    async def _fake_gw(ip: str | None) -> GatewayAuditReport:
        called_gw.append(ip)
        return GatewayAuditReport(
            gateway_ip=ip,
            verdict="clear",
            dns_latency_ms=8.0,
        )

    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=False,
            include_ble=False,
            include_gateway=True,
            lan_hosts=[gw],
            wifi_aps=[
                ScanResult(
                    ssid="Home", bssid="aa:bb:cc:11:22:33", rssi_dbm=-50,
                    noise_dbm=-90, channel=36, channel_width_mhz=80,
                    channel_band="5 GHz", phy_mode="802.11ax",
                    security="WPA2", timestamp=now,
                ),
            ],
            onvif_devices=[],
            gateway_auditor=_fake_gw,
        )
    )
    assert called_gw == ["192.168.1.1"]
    assert report.verdict == "clear"
    assert report.gateway_audit is not None


def test_analysis_streaming_parse_heuristics_and_cached_anonymizer(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    p.write_text(
        json.dumps({"ts": "2026-12-29T10:00:00Z", "type": "roam"}) + "\n"
        + "not json\n"
        + json.dumps({"ts": "2026-12-29T18:00:01Z", "type": "roam"}) + "\n",
        encoding="utf-8",
    )
    rows = parse_jsonl(p)
    assert len(rows) == 2

    # Exact 8-hour jump triggers timezone-mismatch heuristic via O(1) check.
    rep = analyze(rows)
    assert any("Timezone" in ins.title or "时区" in ins.title for ins in rep.insights)

    # Cached regex in Anonymizer.scrub_text invalidates properly on new map() insertions.
    anon = Anonymizer()
    h1 = anon.map("ssid", "MyHomeWifi")
    assert anon.scrub_text("Connected to MyHomeWifi now") == f"Connected to {h1} now"
    h2 = anon.map("ssid", "MyHomeWifi-5G")
    # Longest-first match ensures MyHomeWifi-5G doesn't partially match MyHomeWifi.
    assert anon.scrub_text("Saw MyHomeWifi-5G and MyHomeWifi") == f"Saw {h2} and {h1}"
    # Short alphanumeric handle uses word boundary protection.
    h3 = anon.map("ssid", "AP1")
    assert anon.scrub_text("AP1 and XAP1Y") == f"{h3} and XAP1Y"
