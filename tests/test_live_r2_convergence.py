"""Regression tests for Round 2 live convergence findings (Wave 4)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from diting.ble import BLEDevice, _ble_discriminator, merge_for_display
from diting.lan import LANInventoryPoller
from diting.models import Connection
from diting.tui.detail_modals import BLEDetailScreen


def _apple_dev(ident: str, *, rssi: int, dev_type: str | None, mfg_hex: str) -> BLEDevice:
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    return BLEDevice(
        identifier=ident,
        name=None,
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=rssi,
        rssi_smooth=rssi,
        is_connectable=False,
        first_seen=now,
        last_seen=now,
        ad_count=1,
        type=dev_type,
        manufacturer_hex=mfg_hex,
    )


def test_apple_continuity_0x09_0x16_0x07_discriminators_and_short_findmy_prevent_overmerge():
    # Distinct Apple Proximity (0x16) 8-byte auth tokens at similar RSSI stay separate.
    p1 = _apple_dev("p1", rssi=-70, dev_type="Apple Proximity", mfg_hex="4c00160800d4c2cd133f558e")
    p2 = _apple_dev("p2", rssi=-71, dev_type="Apple Proximity", mfg_hex="4c001608008939968da87cfb")
    assert _ble_discriminator(p1) != _ble_discriminator(p2)

    # Distinct AirPlay Target (0x09) payloads carrying different IPv4s stay separate.
    a1 = _apple_dev("a1", rssi=-74, dev_type="AirPlay target", mfg_hex="4c000908130a0b08ae261b58160800655d3876b58fe0")
    a2 = _apple_dev("a2", rssi=-75, dev_type="AirPlay target", mfg_hex="4c00090813710b0a9db61b581608008214aeac07040a")
    assert _ble_discriminator(a1) != _ble_discriminator(a2)

    # Short 2-byte Find My target status beacons carry zero per-device identity and never collapse.
    f1 = _apple_dev("f1", rssi=-76, dev_type="Find My target", mfg_hex="4c0012020003")
    f2 = _apple_dev("f2", rssi=-77, dev_type="Find My target", mfg_hex="4c0012020003")
    f3 = _apple_dev("f3", rssi=-76, dev_type="Find My target", mfg_hex="4c0012020001")

    merged = merge_for_display([p1, p2, a1, a2, f1, f2, f3])
    assert len(merged) == 7
    assert all(m.merged_count == 1 for m in merged)

    # Identical Apple Proximity token (true RPA rotation of same device) STILL merges!
    p1_rot = _apple_dev("p1-rot", rssi=-71, dev_type="Apple Proximity", mfg_hex="4c00160800d4c2cd133f558e")
    folded = merge_for_display([p1, p1_rot])
    assert len(folded) == 1
    assert folded[0].merged_count == 2


def test_ble_detail_omits_empty_manufacturer_section_when_services_present():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    huami = BLEDevice(
        identifier="51006a41-029d-bfe9-c02a-fd5b463cff9f",
        name="Z-GM0YXG6A",
        vendor="Anhui Huami Information Technology Co., Ltd.",
        vendor_id=None,
        services=("180A", "5A310100000000000000000000000000"),
        rssi_dbm=-69,
        rssi_smooth=-70,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=12,
        type="Amazfit / Zepp",
        device_class="Wearable",
    )
    rendered = BLEDetailScreen(device=huami)._render_body().plain
    assert "Services" in rendered
    assert "(no manufacturer-specific data)" not in rendered
    assert "Manufacturer data" not in rendered


def test_lan_self_host_classifies_from_local_mac_model_without_bonjour(monkeypatch):
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Corp",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-48,
        noise_dbm=-95,
        tx_rate_mbps=286.0,
        channel=165,
        channel_width_mhz=20,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Enterprise",
        mcs_index=11,
        nss=2,
        ip_address="11.10.160.160",
        router_ip="11.10.128.1",
        interface_mac="84:2f:57:9b:15:59",
        timestamp=now,
    )
    monkeypatch.setattr("diting.lan._local_mac_model", lambda: "Mac16,7")
    async def _no_rdns(_ip, *, timeout_s=0.5):
        return None
    monkeypatch.setattr("diting.lan._reverse_dns", _no_rdns)

    poller = LANInventoryPoller(connection_provider=lambda: conn, bonjour_poller=None)
    asyncio.run(poller._merge_arp_into_state([], conn=conn, now=now))
    self_host = poller._state["84:2f:57:9b:15:59"]
    assert self_host.is_self is True
    assert self_host.bonjour_model == "Mac16,7"
    assert self_host.device_class == "laptop"
