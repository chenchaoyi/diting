"""Regression tests for Round 2 desktop reliability, sensing, and i18n fixes."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from diting import ble, i18n
from diting.camera_checkup import (
    assess_ble_surveillance,
    parse_http_camera_banner,
)
from diting.cli import capture_cmd, checkup_cmd, troubleshoot_cmd
from diting.decoders import bthome, eddystone, microsoft_cdp, xiaomi
from diting.gateway_audit import GatewayAuditReport, classify_nxdomain_probe
from diting.mdns import _name_pattern_vendor
from diting.models import Connection


def _ble_dev(**overrides) -> ble.BLEDevice:
    now = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    base = dict(
        identifier="id-1",
        name=None,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-60,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=1,
    )
    base.update(overrides)
    return ble.BLEDevice(**base)


def test_unnamed_ble_cluster_isolates_airtag_from_iphone():
    """An unnamed AirTag within ±10 dB must never collapse into an unnamed iPhone cluster."""
    poller = ble.BLEPoller("", presence_gate_s=0.0)
    iphone = _ble_dev(identifier="iphone-1", type="Nearby Info", device_class="iPhone", rssi_dbm=-60)
    airtag = _ble_dev(identifier="airtag-1", type="AirTag", device_class=None, rssi_dbm=-62)

    cid_iphone = poller._create_cluster(iphone.identifier, iphone)
    assert poller._assign_to_cluster(airtag) is None
    assert cid_iphone != poller._create_cluster(airtag.identifier, airtag)


def test_desktop_peripheral_device_classes():
    assert ble._infer_device_class_from_name("Keychron K2 Pro") == "Keyboard"
    assert ble._infer_device_class_from_name("MX Master 3S") == "Mouse"
    assert ble._infer_device_class_from_name("Mac Studio") == "Mac"


def test_xiaomi_fcc0_supports_128bit_uuid():
    # 28-byte 0xFCC0 payload carrying "Xiaomi 15" (len 9 -> tag 0x29 at byte 14)
    payload = bytearray(28)
    payload[0] = 0x03
    payload[14] = 0x29
    payload[15:24] = b"Xiaomi 15"
    full_uuid = "0000FCC0-0000-1000-8000-00805F9B34FB"
    dev = _ble_dev(
        vendor="Xiaomi",
        vendor_id=None,
        service_data=((full_uuid, payload.hex()),),
    )
    assert xiaomi.xiaomi_fcc0_device_name(dev.service_data) == "Xiaomi 15"
    decoded = xiaomi.decode_fcc0(dev)
    assert decoded is not None
    assert decoded["xiaomi.device_name"] == "Xiaomi 15"


def test_eddystone_etlm_abstain_and_temp_sentinel_omitted():
    # Encrypted eTLM (version 0x01) must abstain rather than emit garbage.
    etlm = bytes([0x20, 0x01]) + bytes(12)
    dev_etlm = _ble_dev(vendor_id=None, service_data=(("FEAA", etlm.hex()),))
    assert eddystone.decode(dev_etlm) is None

    # Plaintext TLM (version 0x00) with 0x8000 temperature sentinel omits temperature_c.
    tlm_no_temp = bytes([0x20, 0x00, 0x0B, 0xB8, 0x80, 0x00, 0, 0, 0, 10, 0, 0, 0, 100])
    dev_tlm = _ble_dev(vendor_id=None, service_data=(("FEAA", tlm_no_temp.hex()),))
    decoded = eddystone.decode(dev_tlm)
    assert decoded is not None
    assert decoded["eddystone.battery_mv"] == 3000
    assert "eddystone.temperature_c" not in decoded


def test_microsoft_cdp_sanitizes_swift_pair_model():
    # CID 0x0006 LE + subtype 0x03 + sub_scenario 0x00 + rssi 0x80 + ANSI-injected name
    raw = bytes([0x06, 0x00, 0x03, 0x00, 0x80]) + b"Evil\x1b[31mPen\x00"
    dev = _ble_dev(vendor="Microsoft", vendor_id=0x0006, manufacturer_hex=raw.hex())
    decoded = microsoft_cdp.decode_swift_pair(dev)
    assert decoded is not None
    assert "\x1b" not in decoded["swift_pair.model"]
    assert "Evil" in decoded["swift_pair.model"]


def test_bthome_parses_pressure_and_illuminance_before_temperature():
    # BTHome v2 unencrypted (0x40), pressure 0x04 (101325 -> 1013.25 hPa), temp 0x02 (2350 -> 23.5 C)
    payload = bytes([0x40, 0x04]) + (101325).to_bytes(3, "little") + bytes([0x02]) + (2350).to_bytes(2, "little")
    dev = _ble_dev(vendor_id=None, service_data=(("FCD2", payload.hex()),))
    decoded = bthome.decode(dev)
    assert decoded is not None
    assert decoded["bthome.pressure_hpa"] == 1013.25
    assert decoded["bthome.temperature_c"] == 23.5


def test_mdns_name_pattern_vendor_matches_prefixed_apple_hostnames():
    assert _name_pattern_vendor("ccys-MacBook-Pro.local.") == "Apple, Inc."
    assert _name_pattern_vendor("Living-Room-HomePod.local.") == "Apple, Inc."


def test_camera_http_banner_word_boundaries_and_feec_fe65_trackers():
    # Substrings like "metaphor" or "canvas" must not trigger camera banner needles.
    assert parse_http_camera_banner(b"HTTP/1.0 200 OK\r\nServer: Metaphor/1.0\r\n\r\n<title>Canvas</title>") is None
    assert parse_http_camera_banner(b"HTTP/1.0 200 OK\r\nServer: Axis/2.0\r\n\r\n<title>AXIS M1065</title>") is not None

    tile_feec = _ble_dev(vendor_id=None, services=("FEEC",))
    chipolo_fe65 = _ble_dev(vendor_id=None, services=("FE65",))
    assert assess_ble_surveillance(tile_feec) is not None
    assert assess_ble_surveillance(chipolo_fe65) is not None


def test_ipv6_ula_rotating_fake_ip_proxy_not_flagged_as_hijack():
    hijacked, fake_ip, ips = classify_nxdomain_probe(["fd00::1"], ["fd00::2"])
    assert hijacked is False
    assert fake_ip is True
    assert ips == ("fd00::1", "fd00::2")


def test_troubleshoot_json_stays_english_under_zh_while_human_translates():
    prev = i18n.get_lang()
    i18n.set_lang(i18n.ZH)
    try:
        conn = Connection(
            ssid="TestWiFi",
            bssid="aa:bb:cc:dd:ee:ff",
            rssi_dbm=-82,
            noise_dbm=-95,
            tx_rate_mbps=433.0,
            channel=36,
            channel_band="5 GHz",
            channel_width_mhz=80,
            phy_mode="802.11ax",
            security="WPA2",
            mcs_index=9,
            nss=2,
            timestamp=datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc),
        )
        res = troubleshoot_cmd.diagnose_from_connection("slow", conn)
        # JSON payload remains stable English.
        assert any("Very weak RSSI" in r for r in res["recommendations"])
        # Human rendering translates recommendations and Tx Rate >= 100.
        rendered = troubleshoot_cmd._render_human(res)
        assert "协商速率 433.0 Mbps" in rendered
        assert "RSSI 过弱" in rendered
    finally:
        i18n.set_lang(prev)


def test_capture_start_json_unknown_sensor_emits_json_error(capsys):
    with pytest.raises(SystemExit) as exc:
        capture_cmd._run_capture(["start", "--name", "s1", "--sensors", "bogus", "--json"])
    assert exc.value.code == 2
    out = capsys.readouterr()
    payload = json.loads(out.err or out.out)
    assert payload["error"]
    assert "bogus" in payload["error"]


def test_checkup_renders_fake_ip_even_when_dns_latency_is_none(capsys):
    from diting.camera_checkup import CheckupReport

    prev = i18n.get_lang()
    i18n.set_lang(i18n.EN)
    try:
        rep = CheckupReport(
            timestamp=datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc),
            verdict="clear",
            lan_hosts_scanned=1,
            wifi_aps_scanned=0,
            onvif_devices=(),
            lan_findings=(),
            wifi_findings=(),
            ports_probed=(),
            wifi_probed=False,
            gateway_audit=GatewayAuditReport(
                gateway_ip="192.168.1.1",
                verdict="clear",
                dns_latency_ms=None,
                dns_fake_ip_proxy=True,
            ),
        )
        checkup_cmd._print_report_human(rep)
        txt = capsys.readouterr().out
        assert "skipped (local Fake-IP VPN/proxy)" in txt
    finally:
        i18n.set_lang(prev)


def test_ble_poller_stop_during_spawn_terminates_proc():
    terminated = []

    class _FakeProc:
        returncode = None
        stdout = None

        def terminate(self) -> None:
            terminated.append(True)
            self.returncode = -15

        async def wait(self) -> int:
            return -15

    async def _run() -> None:
        poller = ble.BLEPoller("fake-helper", presence_gate_s=0.0)

        async def _slow_spawn():
            poller.stop()
            return _FakeProc()

        poller._spawn_override = _slow_spawn
        await poller._reader_loop()

    asyncio.run(_run())
    assert terminated == [True]
