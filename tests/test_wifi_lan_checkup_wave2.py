"""Regression tests for Wave 2: RF-stir physical-radio deduplication, Wi-Fi
scoring / Beacon IE / bonded 5 GHz channels, LAN / Bonjour accuracy, Checkup,
Troubleshoot, and Analysis per-network attribution."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from diting import _helper, lan_probes, macos_backend
from diting.analysis.aggregators import aggregate_per_network, analyze
from diting.ble import BLEDevice
from diting.camera_checkup import (
    OnvifCamera,
    assess_ble_surveillance,
    probe_host_banners,
    run_room_checkup,
)
from diting.cli.troubleshoot_cmd import (
    _localize_check_summary,
    diagnose_from_connection,
    diagnose_from_report,
)
from diting.environment import EnvironmentMonitor
from diting.gateway_audit import assess_gateway_audit
from diting.i18n import set_lang
from diting.lan import LANHost, LANInventoryPoller
from diting.lan_classify import classify as classify_lan
from diting.mdns import BonjourDevice, BonjourPoller
from diting.models import Connection, ScanResult
from diting.network import NetworkInventory
from diting.tui import LANDetailScreen, _lan_row_line
from diting.tui.scoring import _link_score, _merge_current, _recommended_channel


# ------------------------------------------------------------------
# 1. RF-stir physical-radio deduplication
# ------------------------------------------------------------------


def test_environment_monitor_deduplicates_multi_bssid_virtual_aps():
    mon = EnvironmentMonitor(inventory=NetworkInventory())
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # 4 virtual SSIDs on the SAME physical radio (1c:28:af:5e:b3:6x)
    virtual_bssids = [
        ("1c:28:af:5e:b3:60", "Corp-Test"),
        ("1c:28:af:5e:b3:61", "Corp-Internet"),
        ("1c:28:af:5e:b3:63", "Corp-Guest"),
        ("1c:28:af:5e:b3:64", "Corp-Android"),
    ]
    for sec, rssi in [(0, -50), (1, -50), (2, -58), (3, -46), (4, -58)]:
        ts = t0 + timedelta(seconds=sec)
        for bssid, ssid in virtual_bssids:
            mon.ingest(bssid, rssi, ts, ssid=ssid)

    events = mon.fire_events(t0 + timedelta(seconds=4))
    assert len(events) == 1
    # Must stay medium (1 physical radio, NOT 4 independent co-located APs!)
    assert events[0].confidence == "medium"

    # A second spike 1s later on another virtual BSSID of the same radio is suppressed
    mon.ingest("1c:28:af:5e:b3:61", -44, t0 + timedelta(seconds=5), ssid="Corp-Internet")
    assert mon.fire_events(t0 + timedelta(seconds=5)) == []


def test_environment_monitor_fuses_two_distinct_physical_radios_to_high():
    mon = EnvironmentMonitor(inventory=NetworkInventory())
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    for sec, rssi in [(0, -50), (1, -50), (2, -58), (3, -46), (4, -58)]:
        ts = t0 + timedelta(seconds=sec)
        mon.ingest("1c:28:af:5e:b3:60", rssi, ts, ssid="Corp")
        mon.ingest("a8:5b:f7:e1:a3:f0", rssi, ts, ssid="Corp")
    events = mon.fire_events(t0 + timedelta(seconds=4))
    assert len(events) == 2
    assert all(ev.confidence == "high" for ev in events)


# ------------------------------------------------------------------
# 2. Wi-Fi scoring, Beacon IE preservation, security enums, 5 GHz bonding
# ------------------------------------------------------------------


def test_merge_current_preserves_beacon_ie_and_transitional_security_compatible():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Mesh",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-65,
        noise_dbm=-95,
        tx_rate_mbps=200.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11be",
        security="WPA3 Transition",
        mcs_index=9,
        nss=2,
        timestamp=now,
    )
    scan_row = ScanResult(
        ssid="Mesh",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-66,
        noise_dbm=-95,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode=None,
        security="WPA3 Personal",
        timestamp=now,
        bss_load_pct=28,
        bss_station_count=7,
        supports_802_11r=True,
        supports_802_11k=True,
        supports_802_11v=True,
    )
    sibling = ScanResult(
        ssid="Mesh",
        bssid="aa:bb:cc:dd:ee:02",
        rssi_dbm=-50,
        noise_dbm=-95,
        channel=149,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode=None,
        security="WPA3 Personal",
        timestamp=now,
    )
    merged = _merge_current([scan_row, sibling], conn)
    cur = next(r for r in merged if r.bssid == "aa:bb:cc:dd:ee:01")
    assert cur.bss_load_pct == 28
    assert cur.bss_station_count == 7
    assert cur.supports_802_11r is True
    assert cur.supports_802_11k is True
    assert cur.supports_802_11v is True

    # Transitional security must NOT incur -15 "different security" penalty
    sib_score = _link_score(sibling, merged, baseline=conn)
    assert "different security" not in sib_score.reasons

    assert _helper._SECURITY[13] == "WPA3 Transition"
    assert macos_backend._PHY_MODE[7] == "802.11be"


def test_recommended_5g_channel_respects_80mhz_bonded_blocks():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Strong 80 MHz AP on ch 36 occupies 36, 40, 44, 48!
    aps = [
        ScanResult("Busy", "aa:00:00:00:00:01", -48, -95, 36, 80, "5 GHz", None, "WPA2 Personal", now),
    ]
    rec = _recommended_channel(aps, "5G")
    assert rec not in (36, 40, 44, 48)
    assert rec == 149


# ------------------------------------------------------------------
# 3. LAN & Bonjour: dynamic provider, NBNS/UPnP names, self enrichment, lan_classify
# ------------------------------------------------------------------


def test_lan_dynamic_bonjour_provider_self_enrichment_and_nbns_upnp_display():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    bj = BonjourPoller()
    bj._state[("_companion-link._tcp.local.", "MyMac")] = BonjourDevice(
        service_type="_companion-link._tcp.local.",
        name="MyMac",
        host="MyMac.local.",
        port=49152,
        addresses=("192.168.1.10",),
        txt={"rpMd": "Mac16,10"},
        vendor="Apple",
        category="Apple Companion",
        first_seen=now,
        last_seen=now,
    )
    holder: dict[str, BonjourPoller | None] = {"poller": None}
    conn = Connection(
        ssid="Home",
        bssid="aa:bb:cc:dd:ee:01",
        rssi_dbm=-45,
        noise_dbm=-95,
        tx_rate_mbps=400.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Personal",
        mcs_index=9,
        nss=2,
        timestamp=now,
        interface_mac="10:20:30:40:50:60",
        ip_address="192.168.1.10",
        router_ip="192.168.1.1",
    )
    poller = LANInventoryPoller(
        connection_provider=lambda: conn,
        bonjour_poller_provider=lambda: holder["poller"],
    )
    # Bonjour initializes AFTER LANInventoryPoller construction
    holder["poller"] = bj
    asyncio.run(poller._merge_arp_into_state([], conn=conn, now=now, sweep_results={}))
    self_host = poller._state["10:20:30:40:50:60"]
    assert self_host.bonjour_name == "MyMac"
    assert self_host.bonjour_model == "Mac16,10"
    assert self_host.device_class == "desktop"

    # Network reset clears Bonjour state immediately
    bj.reset_network()
    assert bj._state == {}

    # NBNS / UPnP friendly names appear in LAN row and LANDetailScreen
    win_host = LANHost(
        mac="00:11:22:33:44:55",
        ip="192.168.1.25",
        vendor="Dell",
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        first_seen=now,
        last_seen=now,
        is_gateway=False,
        is_self=False,
        is_randomised_mac=False,
        nbns_name="OFFICE-PC",
    )
    assert "OFFICE-PC" in _lan_row_line(win_host, now).plain
    modal = LANDetailScreen(host=win_host)
    body = "\n".join(str(r) for r in modal._render_body().renderables)
    assert "OFFICE-PC" in body


def test_lan_classify_smb_mac_desktop_mac_and_anker_dock():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    def _h(**kw) -> LANHost:
        base = dict(
            mac="08:11:22:33:44:55",
            ip="192.168.1.40",
            vendor=None,
            hostname=None,
            bonjour_name=None,
            bonjour_services=(),
            first_seen=now,
            last_seen=now,
            is_gateway=False,
            is_self=False,
            is_randomised_mac=False,
        )
        base.update(kw)
        return LANHost(**base)

    # SMB-enabled Mac with Screen Sharing / Mac workstation must classify as laptop, not nas
    assert classify_lan(_h(bonjour_services=("File share", "Screen sharing"))) == "laptop"
    # M4 Mac mini (`Mac16,10`) must classify as desktop, not laptop
    assert classify_lan(_h(bonjour_model="Mac16,10")) == "desktop"
    # Anker USB-C Ethernet hub must NOT classify as speaker by OUI alone
    assert classify_lan(_h(vendor_raw="Anker Innovations Limited")) is None


def test_lan_probes_nbns_default_timeout():
    assert lan_probes._NBNS_TIMEOUT_MS_DEFAULT == 250


# ------------------------------------------------------------------
# 4. Checkup, Gateway Audit, Troubleshoot, and Analysis
# ------------------------------------------------------------------


def test_checkup_gateway_zero_mapping_upnp_mesh_vap_and_distant_tracker():
    # UPnP IGD with 0 active mappings keeps verdict clear
    gw = assess_gateway_audit(
        gateway_ip="192.168.1.1",
        upnp_igd_found=True,
        upnp_mappings=(),
        nat_pmp_enabled=False,
        open_ports=(80, 443),
        dns_nxdomain_hijacked=False,
    )
    assert gw.verdict == "clear"
    assert gw.findings == ()

    # Distant AirTag (-96 dBm) downgraded to medium confidence; nearby (-52 dBm) stays high
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    far_tag = BLEDevice(
        identifier="far-1", name=None, vendor="Apple, Inc.", vendor_id=76,
        services=(), rssi_dbm=-96, is_connectable=False, first_seen=now, last_seen=now,
        ad_count=1, type="AirTag", manufacturer_hex="4c001219" + "00" * 25,
    )
    near_tag = BLEDevice(
        identifier="near-1", name=None, vendor="Apple, Inc.", vendor_id=76,
        services=(), rssi_dbm=-52, is_connectable=False, first_seen=now, last_seen=now,
        ad_count=1, type="AirTag", manufacturer_hex="4c001219" + "00" * 25,
    )
    assert assess_ble_surveillance(far_tag).confidence == "medium"
    assert assess_ble_surveillance(near_tag).confidence == "high"

    # Single-SSID mesh radio with hidden backhaul on same /44 BSSID + channel is suppressed
    mesh_named = ScanResult("MyMesh", "aa:bb:cc:dd:ee:10", -45, -95, 36, 80, "5 GHz", None, "WPA3 Personal", now)
    mesh_hidden = ScanResult("", "aa:bb:cc:dd:ee:11", -45, -95, 36, 80, "5 GHz", None, "WPA3 Personal", now)
    report = asyncio.run(run_room_checkup(
        lan_hosts=[], wifi_aps=[mesh_named, mesh_hidden], onvif_devices=[],
        include_ble=False, include_gateway=False,
    ))
    assert report.wifi_findings == ()
    assert report.verdict == "clear"

    # ONVIF host absent from ARP list still gets port-probed
    probed_ips: list[str] = []

    async def _fake_port_prober(ip: str):
        probed_ips.append(ip)
        return (554,)

    onvif_cam = OnvifCamera(ip="192.168.1.99", name="LobbyCam")
    rep_onvif = asyncio.run(run_room_checkup(
        lan_hosts=[], wifi_aps=[], onvif_devices=[onvif_cam],
        port_prober=_fake_port_prober,
    ))
    assert "192.168.1.99" in probed_ips
    assert rep_onvif.lan_findings[0].open_ports == (554,)


def test_probe_host_banners_checks_port_80(monkeypatch):
    checked_http_ports: list[int] = []

    async def _fake_http(ip: str, *, port: int, timeout_s: float = 0.8):
        checked_http_ports.append(port)
        return "Hikvision Web" if port == 80 else None

    monkeypatch.setattr("diting.camera_checkup.probe_http_camera_banner", _fake_http)
    _rtsp, http_b = asyncio.run(probe_host_banners("192.168.1.50", (554,)))
    assert 80 in checked_http_ports
    assert http_b == "Hikvision Web"


def test_troubleshoot_idle_tx_rate_zh_localization_and_per_network_rf_stir():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    idle_conn = Connection(
        ssid="Home", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=-48, noise_dbm=-95,
        tx_rate_mbps=24.0, tx_rate_idle=True, channel=36, channel_width_mhz=80,
        channel_band="5 GHz", phy_mode="802.11ax", security="WPA2 Personal",
        mcs_index=1, nss=2, timestamp=now,
    )
    diag = diagnose_from_connection("slow", idle_conn)
    assert diag["verdict"] == "ok"

    # ZH localization covers normal RSSI/SNR summaries
    set_lang("zh")
    try:
        assert _localize_check_summary("RSSI -46 dBm") == "信号强度 -46 dBm"
        assert _localize_check_summary("SNR 54 dB") == "信噪比 54 dB"
    finally:
        set_lang("en")

    # Log-mode zoom warns when latency monitor was disabled in session_meta
    events = [
        {"ts": "2026-06-01T12:00:00+00:00", "type": "session_meta", "monitors": {"wifi": True, "latency": False}},
        {"ts": "2026-06-01T12:00:01+00:00", "type": "link_state", "state": "associated", "ssid": "Home", "bssid": "aa:aa:aa:00:00:01"},
        {"ts": "2026-06-01T12:00:05+00:00", "type": "rf_stir", "bssid": "bb:bb:bb:00:00:09", "location": "?bb:00:00", "magnitude_db": 4.2, "confidence": "medium"},
    ]
    rep = analyze(events)
    zoom = diagnose_from_report("zoom", rep)
    assert zoom["verdict"] == "warn"
    assert any("disabled" in c["summary"] for c in zoom["checks"])

    # _PerNetworkAcc must NOT fabricate a phantom "Home (bb:bb:bb:00:00:09)" network
    nets = aggregate_per_network(events)
    by_label = {n.network_label: n for n in nets}
    assert "Home (bb:bb:bb:00:00:09)" not in by_label
    assert "Home (aa:aa:aa:00:00:01)" in by_label
    assert by_label["Home (aa:aa:aa:00:00:01)"].counts_by_type.get("rf_stir") == 1


def test_wifi_detail_join_guards_already_connected_bssid():
    from diting.tui.detail_modals import WifiDetailScreen

    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    conn = Connection(
        ssid="Home", bssid="aa:bb:cc:dd:ee:01", rssi_dbm=-48, noise_dbm=-95,
        tx_rate_mbps=400.0, channel=36, channel_width_mhz=80,
        channel_band="5 GHz", phy_mode="802.11ax", security="WPA2 Personal",
        mcs_index=9, nss=2, timestamp=now,
    )
    scan = ScanResult(
        ssid="Home", bssid="AA:BB:CC:DD:EE:01", rssi_dbm=-48, noise_dbm=-95,
        channel=36, channel_width_mhz=80, channel_band="5 GHz",
        phy_mode="802.11ax", security="WPA2 Personal", timestamp=now,
    )
    screen = WifiDetailScreen(scan=scan, connection=conn, inv=NetworkInventory())
    notified: list[tuple[str, str]] = []
    pushed: list[object] = []

    class _FakeApp:
        def notify(self, msg: str, *, severity: str = "information") -> None:
            notified.append((msg, severity))

        def push_screen(self, scr: object, *_a, **_kw) -> None:
            pushed.append(scr)

    # Bypass Textual's mounted-app ContextVar by binding a lightweight stub.
    screen._app_stub = _FakeApp()  # type: ignore[attr-defined]
    from unittest.mock import PropertyMock, patch
    with patch.object(WifiDetailScreen, "app", new_callable=PropertyMock, return_value=screen._app_stub):
        screen.action_wifi_join()
    assert not pushed
    assert notified and "Already connected" in notified[0][0]
