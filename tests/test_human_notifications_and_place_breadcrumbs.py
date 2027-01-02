"""Regression and class-wide guards for human-friendly notifications,
macOS Menu Bar drawer deep-links, additive LAN/BLE identity wire fields,
and ordered `follows_you` place breadcrumbs.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from diting import _watchdog, history_log, i18n
from diting.companion.protocol.events_schema import LOCAL_ONLY_FIELDS, validate_event
from diting.companion.push_summary import push_summary
from diting.event_log import EventLogger
from diting.events import (
    BLEDeviceSeenEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
)
from diting.familiarity import FamiliarityStore
from diting.insights import format_insight_summary
from diting.notify_prefs import NotificationPrefsStore
from diting.outage_log import OutageStore
from diting.threats import ThreatEngine

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_calm_ux_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_calm_ux", REPO_ROOT / "scripts/check_calm_ux.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize(
    "event",
    [
        {
            "type": "loss_burst",
            "target": "wan",
            "target_ip": "223.5.5.5",
            "loss_pct": 60,
        },
        {
            "type": "latency_spike",
            "target": "router",
            "target_ip": "192.168.1.1",
            "rtt_ms": 248.5,
        },
        {
            "type": "lan_host_seen",
            "ip": "192.168.1.128",
            "mac": "de:ad:be:ef:11:22",
            "is_randomised_mac": True,
        },
        {
            "type": "lan_host_seen",
            "ip": "192.168.1.77",
            "mac": "aa:bb:cc:11:22:33",
            "is_randomised_mac": False,
            "hostname": "LivingRoom-AppleTV.local",
            "vendor": "Apple, Inc.",
        },
        {
            "type": "lan_host_dhcp_rotation",
            "previous_ip": "192.168.1.20",
            "new_ip": "192.168.1.88",
            "mac": "aa:bb:cc:44:55:66",
            "vendor": "Xiaomi Communications Co., Ltd.",
            "device_class": "phone",
        },
        {
            "type": "rf_stir",
            "location": "aa:bb:cc:dd:ee:ff",
            "bssid": "aa:bb:cc:dd:ee:ff",
            "magnitude_db": 6.4,
            "confidence": "high",
        },
        {
            "type": "roam",
            "previous_bssid": "11:22:33:44:55:66",
            "new_bssid": "aa:bb:cc:dd:ee:ff",
            "ssid": "Home-5G",
        },
        {
            "type": "network_change",
            "previous_router_ip": "192.168.1.1",
            "new_router_ip": "10.0.0.1",
            "new_ssid": "Office-WiFi",
        },
        {
            "type": "ble_device_seen",
            "identifier": "sid:abcdef012345",
            "rssi_dbm": -58,
        },
        {
            "type": "bonjour_service_seen",
            "name": "A1B2C3D4@Living Room Speaker._raop._tcp.local.",
            "service_type": "_raop._tcp",
            "category": "AirPlay",
        },
        {
            "type": "insight",
            "code": "evil_twin",
            "severity": "critical",
            "detail": {
                "ssid": "Home-5G",
                "known_vendor": "ASUS",
                "new_vendor": "TP-Link Technologies Co., Ltd.",
            },
        },
        {
            "type": "insight",
            "code": "deauth_storm",
            "severity": "critical",
            "detail": {"count": 8},
        },
        {
            "type": "insight",
            "code": "security_downgrade",
            "severity": "critical",
            "detail": {"ssid": "Home-5G", "was": "WPA3", "now": "none"},
        },
        {
            "type": "insight",
            "code": "follows_you",
            "severity": "critical",
            "detail": {
                "identifier": "sid:deadbeefcafe",
                "locations": 3,
                "name": "AirTag",
                "vendor": "Apple, Inc.",
            },
        },
        {
            "type": "insight",
            "code": "latency_without_loss",
            "severity": "info",
            "detail": {},
        },
        {
            "type": "insight",
            "code": "band_steering",
            "severity": "info",
            "detail": {"roams": 4},
        },
    ],
)
def test_class_wide_notifications_and_push_summaries_omit_raw_ips_hex_and_jargon(
    monkeypatch: pytest.MonkeyPatch,
    lang: str,
    event: dict[str, Any],
) -> None:
    monkeypatch.setattr(i18n, "_lang", lang)

    nc = _watchdog.notify_content(event)
    ps = push_summary(event)
    combined = " | ".join((nc["title"], nc["subtitle"], nc["body"], ps))
    lowered = combined.lower()

    banned_substrings = [
        "223.5.5.5",
        "192.168.1.1",
        "192.168.1.128",
        "192.168.1.77",
        "192.168.1.88",
        "10.0.0.1",
        "de:ad:be:ef:11:22",
        "aa:bb:cc:dd:ee:ff",
        "11:22:33:44:55:66",
        "sid:abcdef012345",
        "sid:deadbeefcafe",
        ".local",
        "co., ltd",
        ", inc",
        "evil twin",
        "deauth",
        "on wan:",
        "on router:",
    ]
    if lang == "zh":
        banned_substrings.extend(["wan ", "router "])
    for bad in banned_substrings:
        assert bad not in lowered, f"banned token {bad!r} leaked in {lang}: {combined!r}"


def test_notify_content_drawer_routing_and_macos_notify_argv(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(i18n, "_lang", "zh")

    lan_nc = _watchdog.notify_content(
        {
            "type": "lan_host_seen",
            "ip": "192.168.1.42",
            "mac": "aa:bb:cc:00:11:22",
            "alias": "书房打印机",
            "is_randomised_mac": False,
        }
    )
    assert lan_nc["title"] == "家里 Wi-Fi 接入了新设备"
    assert lan_nc["subtitle"] == "书房打印机"
    assert lan_nc["user_info"] == {
        "drawer": "devices",
        "category": "devices",
        "event_type": "lan_host_seen",
    }

    sec_nc = _watchdog.notify_content(
        {
            "type": "insight",
            "code": "follows_you",
            "severity": "critical",
            "detail": {"locations": 3, "device_type": "AirTag"},
        }
    )
    assert sec_nc["title"] == "无线与网络安全提醒"
    assert "AirTag" in sec_nc["body"]
    assert sec_nc["user_info"] == {
        "drawer": "checkup",
        "category": "security",
        "event_type": "insight",
        "code": "follows_you",
    }

    loss_nc = _watchdog.notify_content(
        {
            "type": "loss_burst",
            "target": "wan",
            "target_ip": "223.5.5.5",
            "loss_pct": 45,
        }
    )
    assert loss_nc["title"] == "外网连接出现丢包"
    assert "外网连接" in loss_nc["subtitle"]
    assert loss_nc["user_info"]["drawer"] == "history"
    assert loss_nc["user_info"]["category"] == "network"

    # Verify `_macos_notify` threads `--subtitle`, `--id`, and `--user-info` JSON to helper.
    recorded_argv: list[tuple[str, ...]] = []

    class _DummyProc:
        async def wait(self) -> int:
            return 0

    async def _fake_exec(*argv: str, **kwargs: Any) -> _DummyProc:
        recorded_argv.append(tuple(argv))
        return _DummyProc()

    from diting import _helper

    fake_bin = tmp_path / "diting-app"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(_helper, "find_helper", lambda: fake_bin)
    monkeypatch.setattr(_watchdog.asyncio, "create_subprocess_exec", _fake_exec)

    prefs_path = tmp_path / "notifications.json"
    prefs = NotificationPrefsStore(prefs_path)
    prefs.update({"desktop_banners": True, "mode": "important"})

    clock = _watchdog.SilenceClock(window_s=60)
    cfg = _watchdog.WatchdogConfig()
    import asyncio

    asyncio.run(
        _watchdog.maybe_notify(
            {
                "type": "lan_host_seen",
                "ip": "192.168.1.42",
                "mac": "aa:bb:cc:00:11:22",
                "alias": "书房打印机",
                "familiarity": "first_time",
            },
            target="lan:aa:bb:cc:00:11:22",
            clock=clock,
            config=cfg,
            prefs=prefs,
        )
    )
    assert len(recorded_argv) == 1
    argv = list(recorded_argv[0])
    assert "--subtitle" in argv
    assert argv[argv.index("--subtitle") + 1] == "书房打印机"
    assert "--id" in argv
    assert argv[argv.index("--id") + 1] == "diting.alert.devices"
    assert "--user-info" in argv
    parsed_ui = json.loads(argv[argv.index("--user-info") + 1])
    assert parsed_ui["drawer"] == "devices"
    assert parsed_ui["category"] == "devices"


def test_event_logger_additive_identity_fields_conform_to_event_schema(
    tmp_path: Path,
) -> None:
    fam = FamiliarityStore(tmp_path / "fam.json")
    fam.set_alias("lan:aa:bb:cc:11:22:33", "客厅电视")
    emitted: list[dict[str, Any]] = []
    logger = EventLogger(None)
    logger._familiarity = fam
    logger.add_observer(emitted.append)

    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    ret = logger.emit_lan_host_seen(
        LANHostSeenEvent(
            timestamp=now,
            ip="192.168.1.66",
            mac="aa:bb:cc:11:22:33",
            vendor="Sony Corporation",
            hostname="bravia.local",
            bonjour_name="Sony Bravia",
            is_randomised_mac=False,
            device_class="tv",
            upnp_friendly_name="Living Room Bravia 4K",
        )
    )
    assert ret is not None
    assert ret["alias"] == "客厅电视"
    assert ret["device_class"] == "tv"
    assert ret["upnp_friendly_name"] == "Living Room Bravia 4K"

    logger.emit_lan_host_dhcp_rotation(
        LANHostDHCPRotationEvent(
            timestamp=now + timedelta(minutes=5),
            mac="aa:bb:cc:11:22:33",
            previous_ip="192.168.1.66",
            new_ip="192.168.1.67",
            vendor="Sony Corporation",
            hostname="bravia.local",
            bonjour_name="Sony Bravia",
            device_class="tv",
            upnp_friendly_name="Living Room Bravia 4K",
        )
    )
    logger.emit_lan_host_left(
        LANHostLeftEvent(
            timestamp=now + timedelta(minutes=10),
            ip="192.168.1.67",
            mac="aa:bb:cc:11:22:33",
            vendor="Sony Corporation",
            hostname="bravia.local",
            bonjour_name="Sony Bravia",
            seen_for_seconds=600.0,
            last_reachable_ago_seconds=12.0,
            is_randomised_mac=False,
            device_class="tv",
            upnp_friendly_name="Living Room Bravia 4K",
        )
    )

    # Stable BLE service-data identity emits `trust_key`, while coarse vendor group omits it.
    logger.emit_ble_device_seen(
        BLEDeviceSeenEvent(
            timestamp=now,
            identifier="uuid-1",
            name=None,
            rssi_dbm=-55,
            vendor="Google",
            vendor_id=0x00E0,
            manufacturer_hex=None,
            device_type="FMDN Tag",
            device_class="tracker",
            service_data_id="feaa:010203040506",
            service_categories=(),
        )
    )
    logger.emit_ble_device_seen(
        BLEDeviceSeenEvent(
            timestamp=now,
            identifier="uuid-2",
            name=None,
            rssi_dbm=-72,
            vendor="Bose",
            vendor_id=0x009E,
            manufacturer_hex=None,
            device_type=None,
            device_class=None,
            service_data_id=None,
            service_categories=(),
        )
    )

    assert len(emitted) == 5
    for payload in emitted:
        wire_payload = {
            k: v for k, v in payload.items() if k not in LOCAL_ONLY_FIELDS
        }
        validate_event(wire_payload)

    ble_stable = emitted[3]
    ble_group = emitted[4]
    assert ble_stable["trust_key"] == "ble:sd:feaa:010203040506"
    assert "trust_key" not in ble_group


def test_ble_mfg_trust_key_uses_hmac_sid_without_raw_hex_and_resolves_trust(
    tmp_path: Path,
) -> None:
    from diting.analysis import Anonymizer, scrub_event

    fam = FamiliarityStore(tmp_path / "fam.json")
    emitted: list[dict[str, object]] = []
    logger = EventLogger.disabled()
    logger._familiarity = fam
    logger.add_observer(emitted.append)

    t0 = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
    logger.emit_ble_device_seen(
        BLEDeviceSeenEvent(
            timestamp=t0,
            identifier="rot-uuid-1",
            name=None,
            vendor=None,
            rssi_dbm=-61,
            service_categories=(),
            vendor_id=0x0157,
            manufacturer_hex="0157aabbccdd",
        )
    )
    assert len(emitted) == 1
    row = emitted[0]
    assert "0157aabbccdd" not in json.dumps(row)
    tk = str(row["trust_key"])
    assert tk.startswith("sid:ble:")

    # Mobile remote `familiarity.trust` sends `key = sid:ble:...`; store resolves to `ble:0157aabbccdd`.
    fam.mark_trusted(tk, kind="ble", now=t0)
    assert fam.is_trusted("ble:0157aabbccdd") is True
    assert fam.trust_state_for(tk) == "confirmed"

    # Anonymizer scrubs both `trust_key` and `places` inside `insight.detail`.
    anon = Anonymizer()
    scrubbed = scrub_event(
        {
            "ts": t0.isoformat(),
            "type": "insight",
            "code": "follows_you",
            "severity": "critical",
            "detail": {
                "identifier": tk,
                "trust_key": tk,
                "locations": 2,
                "places": [
                    {"ssid": "MySecretHomeWiFi", "ts": t0.isoformat()},
                    {"place_name": "Secret Apartment", "ts": t0.isoformat()},
                ],
            },
        },
        anon,
    )
    dumped = json.dumps(scrubbed)
    assert tk not in dumped
    assert "MySecretHomeWiFi" not in dumped
    assert "Secret Apartment" not in dumped


def test_threat_engine_follows_you_records_ordered_places_and_trust_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = ThreatEngine(follows_min_locations=3, cooldown_s=0.0)
    t0 = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)

    def _iso(dt: datetime) -> str:
        return dt.isoformat()

    # Epoch 0: Home-5G
    engine.observe(
        {
            "ts": _iso(t0),
            "type": "session_meta",
            "ssid": "Home-5G",
            "scene": "home",
        }
    )
    engine.observe(
        {
            "ts": _iso(t0 + timedelta(seconds=10)),
            "type": "ble_device_seen",
            "identifier": "uuid-tag-1",
            "stable_id": "sid:112233445566",
            "trust_key": "ble:sd:fd44:aabbccddeeff",
            "device_type": "AirTag",
            "vendor": "Apple, Inc.",
            "familiarity": "first_time",
        }
    )

    # Epoch 1: Cafe-WiFi
    t1 = t0 + timedelta(minutes=25)
    engine.observe(
        {
            "ts": _iso(t1),
            "type": "network_change",
            "previous_router_ip": "192.168.1.1",
            "new_router_ip": "172.20.10.1",
            "previous_ssid": "Home-5G",
            "new_ssid": "Cafe-WiFi",
        }
    )
    engine.observe(
        {
            "ts": _iso(t1 + timedelta(seconds=15)),
            "type": "ble_device_seen",
            "identifier": "uuid-tag-2",
            "stable_id": "sid:112233445566",
            "trust_key": "ble:sd:fd44:aabbccddeeff",
            "device_type": "AirTag",
            "vendor": "Apple, Inc.",
            "familiarity": "occasional",
        }
    )
    assert engine.collect(t1 + timedelta(seconds=20)) == []

    # Epoch 2: Office-5G -> crosses 3 distinct locations, emits `follows_you` with ordered `places`!
    t2 = t0 + timedelta(minutes=55)
    engine.observe(
        {
            "ts": _iso(t2),
            "type": "network_change",
            "previous_router_ip": "172.20.10.1",
            "new_router_ip": "10.10.0.1",
            "previous_ssid": "Cafe-WiFi",
            "new_ssid": "Office-5G",
        }
    )
    engine.observe(
        {
            "ts": _iso(t2 + timedelta(seconds=15)),
            "type": "ble_device_seen",
            "identifier": "uuid-tag-3",
            "stable_id": "sid:112233445566",
            "trust_key": "ble:sd:fd44:aabbccddeeff",
            "device_type": "AirTag",
            "vendor": "Apple, Inc.",
            "familiarity": "occasional",
        }
    )

    alerts = engine.collect(t2 + timedelta(seconds=20))
    assert len(alerts) == 1
    ins = alerts[0]
    assert ins.code == "follows_you"
    assert ins.detail["locations"] == 3
    assert ins.detail["trust_key"] == "ble:sd:fd44:aabbccddeeff"
    places = ins.detail["places"]
    assert [p["ssid"] for p in places] == ["Home-5G", "Cafe-WiFi", "Office-5G"]

    monkeypatch.setattr(i18n, "_lang", "zh")
    zh_summary = format_insight_summary(ins.code, ins.detail)
    assert "AirTag" in zh_summary
    assert "3" in zh_summary


def test_history_log_sweep_omits_raw_probe_ip_and_renders_follows_you_places(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(i18n, "_lang", "zh")
    now_dt = datetime.now(timezone.utc)
    iso = (now_dt - timedelta(minutes=5)).isoformat()
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    events_path = logs_dir / "daemon-events.jsonl"
    rows = [
        {
            "ts": iso,
            "type": "loss_burst",
            "target": "wan",
            "target_ip": "223.5.5.5",
            "loss_pct": 50.0,
        },
        {
            "ts": iso,
            "type": "lan_host_seen",
            "ip": "192.168.1.199",
            "mac": "de:ad:be:ef:99:88",
            "is_randomised_mac": True,
            "familiarity": "first_time",
        },
        {
            "ts": iso,
            "type": "insight",
            "code": "follows_you",
            "severity": "critical",
            "detail": {
                "identifier": "sid:1234",
                "locations": 3,
                "name": "AirTag",
                "places": [
                    {"ssid": "Home-5G"},
                    {"ssid": "Cafe-WiFi"},
                    {"ssid": "Office-5G"},
                ],
            },
        },
    ]
    events_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )

    doc = history_log.query_history(
        since_s=3600.0,
        category="all",
        outage_store=OutageStore(tmp_path / "outages.jsonl"),
        logs_dirs=[logs_dir],
        familiarity_path=tmp_path / "no-fam.json",
        now=now_dt,
    )
    by_type = {e["event_type"]: e for e in doc["entries"]}
    assert "223.5.5.5" not in by_type["loss_burst"]["summary"]
    assert "外网连接" in by_type["loss_burst"]["title"]
    assert "de:ad:be:ef:99:88" not in by_type["lan_host_seen"]["title"].lower()
    assert "未识别设备" in by_type["lan_host_seen"]["title"]
    assert "Home-5G → Cafe-WiFi → Office-5G" in by_type["insight"]["summary"]


def test_calm_ux_gate_rejects_raw_relay_category_fallback_mutation(
    tmp_path: Path,
) -> None:
    calm_ux = _load_calm_ux_module()
    assert calm_ux.check_notification_human_copy_and_relay_fallbacks(REPO_ROOT) == []

    # Mutation sanity: synthetic relay/src/apns.js containing `New ${category} activity` MUST fail.
    fake_relay = tmp_path / "relay/src"
    fake_relay.mkdir(parents=True)
    (fake_relay / "apns.js").write_text(
        "const body = `New ${category} activity`;\n",
        encoding="utf-8",
    )
    errs = calm_ux.check_notification_human_copy_and_relay_fallbacks(tmp_path)
    assert any("New ${category} activity" in e for e in errs)
