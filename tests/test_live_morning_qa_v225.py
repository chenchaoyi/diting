"""Regression tests for live morning self-test fixes (`live-morning-qa-v2-2-5`, v2.2.5)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from diting import i18n
from diting.analysis import analyze, render
from diting.ble import (
    BLEDevice,
    _build_connected_device,
    lookup_name_vendor,
    update_from_line,
)
from diting.cli import companion_cmd, replay_cmd, sensors_cmd, troubleshoot_cmd
from diting.decoders import decode_all
from diting.events import BLEDeviceSeenEvent
from diting.familiarity import familiarity_key
from diting.lan import LANHost, LANInventoryPoller, LANInventoryUpdate
from diting.models import Connection
from diting.network import NetworkInventory
from diting.tui.app import (
    BLEDetailScreen,
    EventsPanel,
    LANDetailScreen,
    _CensusFold,
    _fold_at_launch_census,
    _group_consecutive_ble_seen,
    _lan_diagnostic_lines,
    _looks_like_rotating_id,
    _short_vendor,
)


def _ble_seen(
    vendor: str | None,
    name: str | None,
    *,
    at_launch: bool,
    sec: int,
) -> BLEDeviceSeenEvent:
    return BLEDeviceSeenEvent(
        timestamp=datetime(2026, 12, 8, 9, 58, sec, tzinfo=timezone.utc),
        identifier=f"id-{sec}-{name}",
        name=name,
        vendor=vendor,
        rssi_dbm=-60,
        service_categories=(),
        at_launch=at_launch,
    )


# ---------- 1. Single consolidated session-start census fold ----------


def test_fold_at_launch_census_consolidates_interleaved_groups():
    events = [
        _ble_seen("Apple, Inc.", "Live Arrival", at_launch=False, sec=30),
        _ble_seen("Huami", None, at_launch=True, sec=25),
        _ble_seen("Apple, Inc.", "Magic Keyboard", at_launch=False, sec=20),
        _ble_seen("Microsoft", None, at_launch=True, sec=15),
        _ble_seen("Apple Inc.", None, at_launch=True, sec=10),
    ]
    folded = _fold_at_launch_census(_group_consecutive_ble_seen(events))
    census_rows = [item for item in folded if isinstance(item, _CensusFold)]
    assert len(census_rows) == 1
    assert census_rows[0].total == 3
    # Non-census events stay in original order, single census sits at the bottom.
    assert not isinstance(folded[0], _CensusFold)
    assert not isinstance(folded[1], _CensusFold)
    assert isinstance(folded[-1], _CensusFold)


# ---------- 2. Chronological EventsPanel ----------


def test_events_panel_reorders_backdated_ble_events():
    panel = EventsPanel()
    panel._has_real_event = True
    written: list[str] = []
    panel.write = lambda renderable, *a, **kw: written.append(renderable.plain)  # type: ignore[method-assign]
    panel.clear = lambda *a, **kw: written.clear()  # type: ignore[method-assign]

    inv = NetworkInventory()
    panel.append_event(_ble_seen("Apple, Inc.", "Later", at_launch=False, sec=15), inv)
    panel.append_event(_ble_seen("Apple, Inc.", "Earlier", at_launch=False, sec=10), inv)

    assert len(written) == 2
    assert "Earlier" in written[0]
    assert "Later" in written[1]


# ---------- 3. Narrow rotating-ID detection & familiarity hygiene ----------


def test_rotating_id_preserves_hardware_names_and_excludes_tokens_from_familiarity():
    assert _looks_like_rotating_id("BOE_d49e3b416bd9") is False
    assert _looks_like_rotating_id("HUAWEI_Watch_GT4_1234") is False
    assert _looks_like_rotating_id("NGNSCTGi1VWQot0QpKQUXGV20") is True
    assert _looks_like_rotating_id("NZ1NhvIw3H5T5cSy3kULrJ") is True
    assert _looks_like_rotating_id("0123456789abcdef0123") is True

    # Rotating Base64 app tokens must not generate disposable ble:vn: keys.
    assert familiarity_key(
        "ble",
        vendor_id=0x004C,
        name="NGNSCTGi1VWQot0QpKQUXGV20",
        vendor="Apple, Inc.",
    ) is None
    # Real names still generate stable keys.
    assert familiarity_key(
        "ble",
        vendor_id=0x004C,
        name="ccy's Magic Keyboard",
        vendor="Apple, Inc.",
    ) == "ble:vn:76/ccy's Magic Keyboard"


# ---------- 4. Reachable-gateway LAN fallback & singular 1 host ----------


def test_lan_poller_surfaces_icmp_reachable_gateway_when_arp_is_empty():
    now = datetime.now(timezone.utc)
    conn = Connection(
        ssid="Corp",
        bssid="1c:28:af:5e:9d:b4",
        rssi_dbm=-48,
        noise_dbm=-100,
        tx_rate_mbps=286.0,
        channel=60,
        channel_width_mhz=20,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Enterprise",
        mcs_index=11,
        nss=2,
        timestamp=now,
        interface_mac="84:2f:57:9b:15:59",
        ip_address="11.10.160.160",
        router_ip="11.10.128.1",
    )
    poller = LANInventoryPoller(connection_provider=lambda: conn)
    asyncio.run(
        poller._merge_arp_into_state(
            [],
            conn=conn,
            now=now,
            sweep_results={"11.10.128.1": (True, 5.4, 255)},
        )
    )
    hosts = list(poller._state.values())
    gateways = [h for h in hosts if h.is_gateway]
    assert len(gateways) == 1
    assert gateways[0].ip == "11.10.128.1"
    assert gateways[0].mac == "—"
    assert gateways[0].device_class == "router"
    assert gateways[0].last_rtt_ms == 5.4

    # Once ARP later learns the real MAC for 11.10.128.1, synthetic gw: key is replaced.
    asyncio.run(
        poller._merge_arp_into_state(
            [("11.10.128.1", "aa:bb:cc:dd:ee:01", "en0")],
            conn=conn,
            now=now + timedelta(seconds=60),
            sweep_results={"11.10.128.1": (True, 4.9, 255)},
        )
    )
    gateways2 = [h for h in poller._state.values() if h.is_gateway]
    assert len(gateways2) == 1
    assert gateways2[0].mac == "aa:bb:cc:dd:ee:01"


def test_lan_diagnostic_singular_one_host_in_en_and_zh():
    now = datetime.now(timezone.utc)
    self_host = LANHost(
        mac="84:2f:57:9b:15:59",
        ip="11.10.160.160",
        vendor="Apple",
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        first_seen=now,
        last_seen=now,
        is_gateway=False,
        is_self=True,
        is_randomised_mac=False,
    )
    upd = LANInventoryUpdate(
        hosts=(self_host,),
        subnet="11.10.160.0/24",
        subnet_capped=True,
        cap_prefix=24,
        last_sweep_at=now,
        next_sweep_at=now + timedelta(seconds=60),
    )
    prev = i18n.get_lang()
    try:
        i18n.set_lang("en")
        txt_en = "\n".join(line.plain for line in _lan_diagnostic_lines(upd))
        assert "1 host" in txt_en and "1 hosts" not in txt_en
        i18n.set_lang("zh")
        txt_zh = "\n".join(line.plain for line in _lan_diagnostic_lines(upd))
        assert "1 台主机" in txt_zh
    finally:
        i18n.set_lang(prev)


# ---------- 5. companion status --json ----------


def test_companion_status_json_paired_and_unpaired(monkeypatch, capsys):
    monkeypatch.setattr("diting.companion.state.load_state", lambda: None)
    companion_cmd._run_companion(["status", "--json"])
    assert json.loads(capsys.readouterr().out) == {"paired": False}

    fake = SimpleNamespace(
        channel="ch-1234",
        relay_url="https://diting-relay.ccy.dev",
        last_seq=42,
        camera_enabled=True,
        secretbox_key="TOP_SECRET_MUST_NOT_LEAK",
    )
    monkeypatch.setattr("diting.companion.state.load_state", lambda: fake)
    monkeypatch.setattr("diting.companion.state.load_paired_peers", lambda _ch: [])
    companion_cmd._run_companion(["--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "paired": True,
        "channel": "ch-1234",
        "relay_url": "https://diting-relay.ccy.dev",
        "last_seq": 42,
        "camera_enabled": True,
        "awaiting_peer": True,
        "peers": [],
    }
    assert "secretbox_key" not in payload


# ---------- 6. ZH localization for troubleshoot, analyze, BLEDetailScreen ----------


def test_zh_troubleshoot_analyze_and_ble_detail_localization():
    prev = i18n.get_lang()
    try:
        i18n.set_lang("zh")
        # troubleshoot human rendering translates source, check names & summaries
        ts_res = {
            "scenario": "zoom",
            "source": "log",
            "verdict": "ok",
            "checks": [
                {"name": "packet_loss", "status": "ok", "summary": "0 loss bursts"},
                {"name": "latency_jitter", "status": "ok", "summary": "0 latency spikes"},
                {"name": "disassociations", "status": "ok", "summary": "0 disassociations"},
                {"name": "snr", "status": "ok", "summary": "median SNR 54 dB"},
            ],
            "recommendations": [],
        }
        rendered_ts = troubleshoot_cmd._render_human(ts_res)
        assert "离线日志" in rendered_ts
        assert "丢包" in rendered_ts and "0 次丢包突发" in rendered_ts
        assert "延迟抖动" in rendered_ts and "0 次延迟尖峰" in rendered_ts
        assert "断连" in rendered_ts and "0 次断连" in rendered_ts
        assert "信噪比" in rendered_ts and "SNR 中位数 54 dB" in rendered_ts

        # analyze translates location permission value under ZH
        report = analyze([
            {
                "ts": "2026-12-08T09:57:22+08:00",
                "type": "session_meta",
                "scene": "office",
                "monitors": {"wifi": {"active": True}},
                "permissions": {"location": "granted"},
            },
        ])
        rendered_an = render(report)
        assert "位置权限：已授权" in rendered_an
        assert "位置权限：granted" not in rendered_an

        # BLEDetailScreen translates AirPlay target -> AirPlay 接收
        now = datetime.now(timezone.utc)
        dev = BLEDevice(
            identifier="f78dc519",
            name=None,
            vendor="Apple, Inc.",
            vendor_id=0x004C,
            services=(),
            rssi_dbm=-60,
            is_connectable=False,
            first_seen=now,
            last_seen=now,
            ad_count=1,
            type="AirPlay target",
            device_class="iPhone",
            manufacturer_hex="4c0009081303",
        )
        screen = BLEDetailScreen(device=dev)
        plain = screen._render_body().plain
        assert "AirPlay 接收" in plain
        assert "AirPlay target" not in plain
    finally:
        i18n.set_lang(prev)


# ---------- 7. Replay link_sample, scan_summary & rotating token masking ----------


def test_replay_formats_link_sample_scan_summary_and_masks_ble_token():
    line_ls = replay_cmd._summarize_event({
        "type": "link_sample",
        "bssid": "1c:28:af:5e:9d:b4",
        "quality": {
            "rssi_dbm": -46,
            "snr_db": 54,
            "channel": 60,
            "phy_mode": "802.11ax",
            "tx_rate_mbps": 286.0,
        },
    })
    assert "{" not in line_ls
    assert "RSSI -46 dBm" in line_ls and "SNR 54 dB" in line_ls and "ch 60" in line_ls

    line_ss = replay_cmd._summarize_event({
        "type": "scan_summary",
        "neighbor_count": 84,
        "co_channel_count": 5,
        "current_channel": 60,
    })
    assert line_ss == "84 APs · 5 co-channel (ch 60)"

    line_ble = replay_cmd._summarize_event({
        "type": "ble_device_seen",
        "name": "NGNSCTGi1VWQot0QpKQUXGV20",
        "device_class": "iPhone",
        "vendor": "Apple, Inc.",
    })
    assert line_ble == "iPhone"


# ---------- 8 & 9. Apple vendor unification, BLE scan fields, brands & LAN detail dedup ----------


def test_ble_vendor_unification_scan_fields_and_brand_classes():
    assert _short_vendor("Apple Inc.") == "Apple, Inc."
    assert lookup_name_vendor("SIBYL WS200 PRO-APP") == "SIBYL"
    assert lookup_name_vendor("WUQIAIRLITE") == "Wuqi"

    devices: dict[str, BLEDevice] = {}
    update_from_line(
        devices,
        json.dumps({"id": "band-1", "name": "HUAWEI Band 11 Pro-144", "rssi_dbm": -78}),
        vendors={},
    )
    band = devices.get("band-1")
    assert band is not None
    assert band.device_class == "Fitness Band"

    kb = _build_connected_device(
        {"id": "38-09-fb-0b-be-60", "name": "ccy's Magic Keyboard", "service_uuids": ["1812"], "connected": True},
        prior=None,
        ouis={},
    )
    assert kb is not None
    assert kb.device_class == "Keyboard"

    now = datetime.now(timezone.utc)
    ble_d = BLEDevice(
        identifier="ap-max",
        name="AirPods Max",
        vendor="Apple, Inc.",
        vendor_id=0x004C,
        services=(),
        rssi_dbm=-48,
        is_connectable=True,
        first_seen=now,
        last_seen=now,
        ad_count=1,
        type="AirPods",
        device_class="Headphones",
    )
    d_json = sensors_cmd._ble_device_to_dict(ble_d, decode_all)
    assert d_json["device_class"] == "Headphones"


def test_lan_detail_deduplicates_trivial_corporate_suffix_only():
    now = datetime.now(timezone.utc)
    apple_host = LANHost(
        mac="84:2f:57:9b:15:59",
        ip="11.10.160.160",
        vendor="Apple",
        vendor_raw="Apple, Inc.",
        hostname=None,
        bonjour_name=None,
        bonjour_services=(),
        first_seen=now,
        last_seen=now,
        is_gateway=False,
        is_self=True,
        is_randomised_mac=False,
    )
    body = LANDetailScreen(host=apple_host)._render_body()
    rendered = "\n".join(getattr(r, "plain", str(r)) for r in body.renderables)
    assert "Apple" in rendered
    assert "Apple, Inc." not in rendered
