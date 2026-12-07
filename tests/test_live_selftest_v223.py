"""Regression tests for live self-test fixes (v2.2.3)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import io
import json
from datetime import datetime, timezone

from diting import i18n
from diting.ble import BLEDevice, _build_device
from diting.camera_checkup import run_room_checkup
from diting.cli.checkup_cmd import _print_report_human
from diting.cli.sensors_cmd import _print_scan_human
from diting.decoders import decode_all
from diting.events import BLEDeviceSeenEvent
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory


def _make_fake_redacted_iface():
    class _Chan:
        def channelNumber(self):
            return 60

        def channelWidth(self):
            return 1

        def channelBand(self):
            return 2

    class _Iface:
        def wlanChannel(self):
            return _Chan()

        def ssid(self):
            return None

        def bssid(self):
            return None

        def interfaceName(self):
            return "en0"

        def rssiValue(self):
            return -47

        def noiseMeasurement(self):
            return -100

        def transmitRate(self):
            return 286.0

        def maximumLinkSpeed(self):
            return 229

        def mcsIndex(self):
            return 11

        def numberOfSpatialStreams(self):
            return 2

        def activePHYMode(self):
            return 6

        def security(self):
            return 9

        def countryCode(self):
            return None

        def hardwareAddress(self):
            return "84:2f:57:9b:15:59"

    return _Iface()


def test_helper_connection_identity_fills_redacted_wifi_and_permission(monkeypatch):
    """When CoreWLAN and SCDynamicStore are redacted, MacOSWiFiBackend uses
    the granted helper's `connection` probe to populate ssid/bssid and reports
    permission_state == 'granted'."""
    from diting import _dynamic_store, _helper, macos_backend

    calls: list[str] = []

    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _iface: _dynamic_store.CachedAssociation(ssid=None, bssid=None, channel=None),
    )
    monkeypatch.setattr(
        _dynamic_store,
        "read_ipv4_and_router",
        lambda _iface="": ("11.10.160.160", "11.10.128.1"),
    )

    def _fake_conn_id(binary: str, timeout: float = 6.0) -> dict:
        calls.append(binary)
        return {
            "name": "en0",
            "ssid": "Office-Corp",
            "bssid": "1c:28:af:5e:9d:b4",
            "channel": 60,
            "country_code": "CN",
        }

    monkeypatch.setattr(_helper, "connection_identity", _fake_conn_id)

    b = macos_backend.MacOSWiFiBackend.__new__(macos_backend.MacOSWiFiBackend)
    b._client = type("_C", (), {"interface": lambda _self: _make_fake_redacted_iface()})()
    b._helper_path = "/tmp/fake-diting-tianer"
    b._helper_iface_meta = {}
    b._helper_conn_probe_ts = 0.0
    b._last_tx_rate_mbps = None
    b._last_tx_rate_key = (None, None)

    conn = b.get_connection()
    assert conn is not None
    assert conn.ssid == "Office-Corp"
    assert conn.bssid == "1c:28:af:5e:9d:b4"
    assert conn.country_code == "CN"
    assert b.permission_state() == "granted"
    # Second call reuses cache without spawning another helper subprocess.
    assert len(calls) == 1


def test_helper_scan_meta_reused_without_extra_connection_probe(monkeypatch):
    """Cached `scan()` interface metadata with matching channel satisfies
    `get_connection()` without spawning `diting-tianer connection`."""
    from diting import _dynamic_store, _helper, macos_backend

    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _iface: _dynamic_store.CachedAssociation(ssid=None, bssid=None, channel=None),
    )
    monkeypatch.setattr(
        _dynamic_store,
        "read_ipv4_and_router",
        lambda _iface="": ("11.10.160.160", "11.10.128.1"),
    )

    def _boom(*_a, **_kw):
        raise AssertionError("connection_identity should not be called when scan meta is fresh")

    monkeypatch.setattr(_helper, "connection_identity", _boom)

    b = macos_backend.MacOSWiFiBackend.__new__(macos_backend.MacOSWiFiBackend)
    b._client = type("_C", (), {"interface": lambda _self: _make_fake_redacted_iface()})()
    b._helper_path = "/tmp/fake-diting-tianer"
    b._helper_iface_meta = {
        "ssid": "Office-Corp",
        "bssid": "1c:28:af:5e:9d:b4",
        "channel": 60,
        "country_code": "CN",
    }
    b._helper_conn_probe_ts = 0.0
    b._last_tx_rate_mbps = None
    b._last_tx_rate_key = (None, None)

    conn = b.get_connection()
    assert conn is not None
    assert conn.ssid == "Office-Corp"
    assert conn.bssid == "1c:28:af:5e:9d:b4"
    assert b.permission_state() == "granted"


def test_connection_panel_ip_router_spacing_and_footnote_gating():
    """IP / Router keeps visible whitespace before the IPv4 address, and the
    Tx/Max divergence footnote is omitted when Tx > Max hides the Max field."""
    from rich.console import Console
    from diting.tui.app import ConnectionPanel

    def _render(conn: Connection) -> str:
        panel = ConnectionPanel()
        captured: list[object] = []
        panel.update = lambda renderable: captured.append(renderable)  # type: ignore[method-assign]
        panel.update_connection(conn, NetworkInventory())
        buf = io.StringIO()
        con = Console(file=buf, width=120, force_terminal=False, color_system=None)
        con.print(captured[-1])
        return buf.getvalue()

    i18n.set_lang(i18n.EN)
    conn_inverted = Connection(
        ssid="Office-Corp",
        bssid="1c:28:af:5e:9d:b4",
        rssi_dbm=-47,
        noise_dbm=-100,
        tx_rate_mbps=286.0,
        channel=60,
        channel_width_mhz=20,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Enterprise",
        mcs_index=11,
        nss=2,
        timestamp=datetime.now(timezone.utc),
        interface_mac="84:2f:57:9b:15:59",
        country_code="CN",
        ip_address="11.10.160.160",
        router_ip="11.10.128.1",
        max_link_speed_mbps=229,
    )
    rendered_inv = _render(conn_inverted)
    assert "IP / Router  11.10.160.160" in rendered_inv
    assert "IP / Router11.10.160.160" not in rendered_inv
    assert "Tx and Max use different CoreWLAN APIs" not in rendered_inv

    conn_normal = replace(
        conn_inverted, tx_rate_mbps=200.0, max_link_speed_mbps=286,
    )
    rendered_norm = _render(conn_normal)
    assert "Tx and Max use different CoreWLAN APIs" in rendered_norm


def test_group_consecutive_ble_seen_chronological_and_at_launch_isolated():
    """Newest-first BLE runs never format backwards timestamps (e.g. 08 -> 07),
    and at_launch=False events never absorb adjacent at_launch=True events."""
    from diting.tui.app import (
        _format_ble_device_seen_event,
        _group_consecutive_ble_seen,
    )

    def _ev(sec: int, *, at_launch: bool, ident: str) -> BLEDeviceSeenEvent:
        return BLEDeviceSeenEvent(
            timestamp=datetime(2026, 12, 7, 14, 47, sec, tzinfo=timezone.utc),
            identifier=ident,
            name=None,
            vendor="Anhui Huami Information Technology Co., Ltd.",
            rssi_dbm=-70,
            service_categories=(),
            at_launch=at_launch,
        )

    # Newest-first list: 08 (non-launch), then 08 & 07 (launch)
    events = [
        _ev(9, at_launch=False, ident="a"),
        _ev(8, at_launch=True, ident="b"),
        _ev(7, at_launch=True, ident="c"),
    ]
    grouped = _group_consecutive_ble_seen(events)
    assert len(grouped) == 2
    assert grouped[0][1] == 1 and grouped[0][0].at_launch is False
    rep, count, latest = grouped[1]
    assert count == 2
    assert rep.at_launch is True
    assert rep.timestamp < latest.timestamp  # earliest -> latest, never backwards
    rendered = _format_ble_device_seen_event(rep, count=count, latest=latest).plain
    assert ":47:07" in rendered and "→ " in rendered
    assert rendered.index(":47:07") < rendered.index(":47:08")

    # Same-second run omits redundant arrow.
    same_sec = [_ev(8, at_launch=False, ident="x"), _ev(8, at_launch=False, ident="y")]
    g_same = _group_consecutive_ble_seen(same_sec)
    rendered_same = _format_ble_device_seen_event(
        g_same[0][0], count=g_same[0][1], latest=g_same[0][2]
    ).plain
    assert "→" not in rendered_same


def test_scan_human_output_sorted_and_decoded():
    """`diting scan` human output sorts Wi-Fi by RSSI descending with (hidden),
    and sorts BLE with decoded vendor/type instead of opaque UUIDs."""
    buf = io.StringIO()
    _print_scan_human(
        {
            "wifi": [
                {"ssid": "WeakNet", "rssi_dbm": -84, "channel": 40, "channel_band": "5 GHz"},
                {"ssid": None, "rssi_dbm": -41, "channel": 11, "channel_band": "2.4 GHz"},
                {"ssid": "StrongNet", "rssi_dbm": -52, "channel": 60, "channel_band": "5 GHz"},
            ],
            "ble": [
                {
                    "identifier": "ca677346-3c1a-7955-c023-2018822c9943",
                    "name": None,
                    "vendor": "Apple, Inc.",
                    "type": "AirPlay target",
                    "rssi_dbm": -65,
                    "is_connected": False,
                },
                {
                    "identifier": "38-09-fb-0b-be-60",
                    "name": "Magic Keyboard",
                    "vendor": "Apple, Inc.",
                    "type": None,
                    "rssi_dbm": None,
                    "is_connected": True,
                },
                {
                    "identifier": "3fcd5015-5156-a66d-5ffb-eda1408e8b96",
                    "name": None,
                    "vendor": "Microsoft",
                    "type": None,
                    "rssi_dbm": -51,
                    "is_connected": False,
                    "decoded": {"ms_cdp.device_type_name": "Windows Desktop"},
                },
            ],
        },
        chrome=buf,
    )
    out = buf.getvalue()
    assert out.index(i18n.t("(hidden)")) < out.index("StrongNet") < out.index("WeakNet")
    assert "ch 60 (5 GHz)" in out
    assert "ca677346-3c1a-7955" not in out
    assert "Apple, Inc. · AirPlay target" in out
    assert "Microsoft · Windows Desktop" in out
    assert out.index("Magic Keyboard") < out.index("Windows Desktop") < out.index("AirPlay target")


def test_capture_accepts_positional_session_name(monkeypatch, tmp_path, capsys):
    """`diting capture status/stop/tail <name>` works without `--name`."""
    from diting.cli.capture_cmd import _run_capture
    from diting.sessions import SessionStore

    monkeypatch.setenv("DITING_STATE_DIR", str(tmp_path))
    store = SessionStore()
    cap = tmp_path / "demo.jsonl"
    cap.write_text('{"type":"session_meta"}\n', encoding="utf-8")
    rec_path = store._record_path("demo")
    rec_path.parent.mkdir(parents=True, exist_ok=True)
    rec_path.write_text(
        json.dumps(
            {
                "name": "demo",
                "pid": 999999,
                "status": "exited",
                "sensors": "wifi",
                "capture_path": str(cap),
                "started_at": "2026-12-07T00:00:00Z",
                "duration": "10s",
            }
        ),
        encoding="utf-8",
    )
    assert store.read_record("demo") is not None

    _run_capture(["status", "demo"])
    assert "name: demo" in capsys.readouterr().out

    _run_capture(["tail", "demo", "-n", "1"])
    assert '{"type":"session_meta"}' in capsys.readouterr().out

    _run_capture(["stop", "demo"])
    assert "demo" in capsys.readouterr().out


def test_checkup_suppresses_colocated_enterprise_hidden_vap_and_localizes_zh(capsys):
    """Co-located hidden VAPs on a multi-SSID enterprise AP are not flagged,
    standalone close hidden APs still are, and ZH human output translates
    reasons/timeout notes."""
    ts = datetime.now(timezone.utc)
    aps = [
        # Enterprise AP 1c:28:af:5e:9d:a* on ch 11 with 2 named SSIDs + 1 hidden VAP
        ScanResult(
            ssid="Corp-Guest", bssid="1c:28:af:5e:9d:a3", rssi_dbm=-41, noise_dbm=None,
            channel=11, channel_width_mhz=20, channel_band="2.4 GHz",
            phy_mode=None, security="Open", timestamp=ts,
        ),
        ScanResult(
            ssid="Corp-Staff", bssid="1c:28:af:5e:9d:a4", rssi_dbm=-41, noise_dbm=None,
            channel=11, channel_width_mhz=20, channel_band="2.4 GHz",
            phy_mode=None, security="WPA2 Enterprise", timestamp=ts,
        ),
        ScanResult(
            ssid=None, bssid="1c:28:af:5e:9d:a2", rssi_dbm=-41, noise_dbm=None,
            channel=11, channel_width_mhz=20, channel_band="2.4 GHz",
            phy_mode=None, security="Open", timestamp=ts,
        ),
        # Standalone close hidden AP on an unrelated BSSID -> still flagged
        ScanResult(
            ssid=None, bssid="de:ad:be:ef:00:11", rssi_dbm=-44, noise_dbm=None,
            channel=6, channel_width_mhz=20, channel_band="2.4 GHz",
            phy_mode=None, security="Open", timestamp=ts,
        ),
    ]
    report = asyncio.run(
        run_room_checkup(
            include_wifi=True,
            include_ports=False,
            lan_hosts=[],
            onvif_devices=[],
            wifi_aps=aps,
        )
    )
    assert len(report.wifi_findings) == 1
    assert report.wifi_findings[0].bssid == "de:ad:be:ef:00:11"

    from dataclasses import replace

    report_with_err = replace(
        report,
        errors=("LAN sweep timed out after 8s — re-run with a larger --duration",),
    )
    i18n.set_lang(i18n.ZH)
    _print_report_human(report_with_err)
    out = capsys.readouterr().out
    assert "极近距离隐藏 SSID（-44 dBm >= -55 dBm）" in out
    assert "局域网扫描在 8s 后超时" in out
    assert "hidden SSID at very close range" not in out


def test_airpods_max_single_battery_decode():
    """Live AirPods Max (0x0A20) Proximity Pairing frame emits single
    `battery_pct` instead of bogus 0% right/case values."""
    now = datetime.now(timezone.utc)
    d = BLEDevice(
        identifier="4bb8aabb-e08f-d59b-4d1c-563ff86f108d",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=76,
        services=(),
        rssi_dbm=-86,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=1,
        manufacturer_hex="4c000719010a20020990060f404bdf8757b4a842bf246cf35af01ef694",
    )
    out = decode_all(d)
    assert out["apple_proximity.model"] == "AirPods Max"
    assert out["apple_proximity.battery_pct"] == 90
    assert "apple_proximity.battery_right_pct" not in out
    assert "apple_proximity.battery_case_pct" not in out
    assert "apple_proximity.lid_open_count" not in out


def test_xiaomi_fcc0_decodes_device_name_into_ble_device():
    """Real Xiaomi HyperOS `0xFCC0` service data decodes `Xiaomi 15` in both
    the decoder output and `BLEDevice.type`."""
    fcc0_hex = "03000135868bc6061b3f80170103295869616f6d69203135b1020101"
    dev = _build_device(
        {
            "id": "1adb95b8-d42d-c388-f750-914821df72a7",
            "rssi_dbm": -78,
            "is_connectable": True,
            "service_data": {"FCC0": fcc0_hex},
        },
        prior=None,
        vendors={},
    )
    assert dev is not None
    assert dev.type == "Xiaomi 15"
    out = decode_all(dev)
    assert out["xiaomi.service_uuid"] == "FCC0"
    assert out["xiaomi.device_name"] == "Xiaomi 15"


def test_ble_closest_and_services_summary_polish():
    """BLE Closest shows decoded class/type + short vendor; Services column
    skips vendor-mapped 128-bit UUIDs and compacts Device Information."""
    from diting.tui.app import _ble_closest_line, _ble_services_summary

    now = datetime.now(timezone.utc)
    iphone = BLEDevice(
        identifier="eff77105-814b-5cbb-f619-b5b050b17b9d",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=76,
        services=(),
        rssi_dbm=-48,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=3,
        device_class="iPhone",
    )
    i18n.set_lang(i18n.EN)
    closest = _ble_closest_line([iphone]).plain
    assert "iPhone (Apple, Inc.)" in closest

    # Long legal registrant still compacts via _short_vendor in Closest.
    huami = replace(
        iphone,
        vendor="Anhui Huami Information Technology Co., Ltd.",
        device_class=None,
        name="Amazfit Bip",
    )
    assert "Amazfit Bip (Huami)" in _ble_closest_line([huami]).plain

    summary_en = _ble_services_summary(
        ("180A", "5A310100-0000-0000-0000-000000000000"),
        vendor="Anhui Huami Information Technology Co., Ltd.",
    )
    assert summary_en == "Device Info"

    i18n.set_lang(i18n.ZH)
    summary_zh = _ble_services_summary(
        ("180A", "5A310100-0000-0000-0000-000000000000"),
        vendor="Anhui Huami Information Technology Co., Ltd.",
    )
    assert summary_zh == "设备信息"

    # Printer001 resolves cleanly to "Printer", not "Printer (unknown)".
    printer = _build_device(
        {"id": "04b8f565-2fb8-faae-ac7d-6ddd405f54e5", "name": "Printer001", "rssi_dbm": -72},
        prior=None,
        vendors={},
    )
    assert printer is not None
    assert printer.vendor == "Printer"
