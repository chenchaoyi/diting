"""Generate the canonical protocol artifacts (schema + fixtures + manifest).

Run as ``python -m diting.companion.protocol._generate`` to (re)write the
committed artifacts under this package. The reproducibility test
re-invokes :func:`generate` into a temp dir and asserts byte-equality, so
the committed files can never be hand-edited out of sync with the writer.

Golden event fixtures are produced by the REAL
``diting.event_log.EventLogger`` against fixed inputs with the timezone
forced to ``Asia/Shanghai`` (so the local-TZ offset renders as a stable
``+08:00``). ``session_meta`` is the one line whose dynamic fields
(hostname, package version) are normalised to fixture-stable placeholders
after capture, since those are environment-derived.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..protocol import apns, auth, pairing
from ..protocol.events_schema import LOCAL_ONLY_FIELDS as _LOCAL_ONLY_FIELDS
from ..protocol.events_schema import build_json_schema
from ..protocol.messages import build_command_schema, build_media_schema
from ..protocol.version import PROTOCOL_VERSION, SUPPORTED_VERSIONS
from ...event_log import EventLogger
from ...events import (
    BLEDeviceLeftEvent,
    BLEDeviceSeenEvent,
    BonjourServiceLeftEvent,
    BonjourServiceSeenEvent,
    InsightEvent,
    LANActiveProbeConsentedEvent,
    LANHostDHCPRotationEvent,
    LANHostLeftEvent,
    LANHostSeenEvent,
    LatencySpikeEvent,
    LinkStateEvent,
    LossBurstEvent,
    NetworkChangeEvent,
    RFStirEvent,
)
from ...poller import RoamEvent

# A fixed instant rendered in a canonical +08:00 zone, so fixtures are
# reproducible on any host regardless of its clock zone. EventLogger._iso
# renders in system-local tz; we capture the real line then pin its `ts`
# to this canonical value (the format is identical: ``.astimezone(tz)
# .isoformat()``), the same normalisation used for session_meta's
# environment-derived fields.
_CANON_TZ = timezone(timedelta(hours=8))
_BASE = datetime(2026, 5, 20, 4, 0, 0, tzinfo=timezone.utc)
_FIXTURE_HOSTNAME = "mac-fixture"
_FIXTURE_VERSION = "0.0.0-fixture"


def _canon_ts(i: int) -> str:
    return (_BASE + timedelta(seconds=i)).astimezone(_CANON_TZ).isoformat()


def _ts(i: int) -> datetime:
    return _BASE + timedelta(seconds=i)


def _emit_event_lines() -> list[str]:
    """Run the real EventLogger over one constructed event per wire type,
    in EVENT_SPEC order, and return the captured JSONL lines."""
    buf = io.StringIO()
    log = EventLogger(buf, owns_sink=False)

    # 0 session_meta (dynamic fields normalised below)
    log.emit_session_meta(
        scene="home", scene_source="env_var",
        ssid="咖啡馆", gateway_ip="192.168.1.1", now=_ts(0),
    )
    # 1 link_state
    log.emit_link_state(LinkStateEvent(
        timestamp=_ts(1), state="associated",
        bssid="AA:BB:CC:DD:EE:01", ssid="咖啡馆",
    ))
    # 2 roam (exercises optional kind/ssid/vendor fields)
    log.emit_roam(
        RoamEvent(
            timestamp=_ts(2),
            previous_bssid="AA:BB:CC:DD:EE:01", previous_channel=36,
            new_bssid="AA:BB:CC:DD:EE:02", new_channel=149,
            previous_ssid="咖啡馆", new_ssid="咖啡馆",
        ),
        kind="inter_ap", ssid="咖啡馆",
        previous_vendor="Xiaomi, Inc.", new_vendor="Apple, Inc.",
    )
    # 3 rf_stir
    log.emit_rf_stir(RFStirEvent(
        timestamp=_ts(3), bssid="AA:BB:CC:DD:EE:01", location="2F-书房",
        magnitude_db=4.2, duration_s=5.0, confidence="high",
        mode="co_located", ssid="咖啡馆",
    ))
    # 4 latency_spike
    log.emit_latency_spike(LatencySpikeEvent(
        timestamp=_ts(4), target="router", target_ip="192.168.1.1",
        rtt_ms=250.5, loss_pct=0.0,
    ))
    # 5 loss_burst
    log.emit_loss_burst(LossBurstEvent(
        timestamp=_ts(5), target="wan", target_ip="8.8.8.8",
        loss_pct=20.0, lost_in_window=3,
    ))
    # 6 network_change
    log.emit_network_change(NetworkChangeEvent(
        timestamp=_ts(6),
        previous_router_ip="192.168.1.1", new_router_ip="10.0.0.1",
        previous_ssid="咖啡馆", new_ssid="Home",
        previous_bssid="AA:BB:CC:DD:EE:01", new_bssid="AA:BB:CC:DD:EE:09",
    ))
    # 7 ble_device_seen (all optionals + at_launch)
    log.emit_ble_device_seen(BLEDeviceSeenEvent(
        timestamp=_ts(7), identifier="abc123", name="Magic Keyboard",
        vendor="Apple, Inc.", rssi_dbm=-55, service_categories=("HID",),
        device_type="Find My target", device_class="iPhone", at_launch=True,
    ))
    # 8 ble_device_left (None-omit + empty [] categories)
    log.emit_ble_device_left(BLEDeviceLeftEvent(
        timestamp=_ts(8), identifier="abc123", name=None,
        vendor="Apple, Inc.", last_rssi_dbm=-60, service_categories=(),
        seen_for_seconds=300.5, device_type=None, device_class=None,
    ))
    # 9 bonjour_service_seen (CJK instance name)
    log.emit_bonjour_service_seen(BonjourServiceSeenEvent(
        timestamp=_ts(9), service_type="_airplay._tcp.local.",
        name="客厅电视._airplay._tcp.local.", host="Living-TV",
        category="AirPlay", vendor="Apple, Inc.", addresses=("192.168.1.42",),
    ))
    # 10 bonjour_service_left (None-omit)
    log.emit_bonjour_service_left(BonjourServiceLeftEvent(
        timestamp=_ts(10), service_type="_airplay._tcp.local.",
        name="客厅电视._airplay._tcp.local.", host=None, category=None,
        vendor=None, seen_for_seconds=7200.0,
    ))
    # 11 lan_host_seen
    log.emit_lan_host_seen(LANHostSeenEvent(
        timestamp=_ts(11), mac="DE:AD:BE:EF:00:01", ip="192.168.1.42",
        vendor="Apple, Inc.", hostname="my-mbp.local", bonjour_name="ccy-MBP",
        is_randomised_mac=False,
    ))
    # 12 lan_host_left (None-omit + last_reachable_ago_seconds present)
    log.emit_lan_host_left(LANHostLeftEvent(
        timestamp=_ts(12), mac="DE:AD:BE:EF:00:01", ip="192.168.1.42",
        vendor="Apple, Inc.", hostname=None, bonjour_name=None,
        is_randomised_mac=False, seen_for_seconds=3600.0,
        last_reachable_ago_seconds=120.5,
    ))
    # 13 lan_host_dhcp_rotation
    log.emit_lan_host_dhcp_rotation(LANHostDHCPRotationEvent(
        timestamp=_ts(13), mac="DE:AD:BE:EF:00:01",
        previous_ip="192.168.1.42", new_ip="192.168.1.77",
        vendor="Apple, Inc.", hostname="my-mbp.local", bonjour_name=None,
    ))
    # 14 lan_active_probe_consented
    log.emit_lan_active_probe_consented(LANActiveProbeConsentedEvent(
        timestamp=_ts(14), scene="public", ssid="HotelGuest",
        nbns_packets=8, ssdp_packets=1, mdns_packets=1,
    ))
    # 15 insight (v2) — nested detail; the generator strips the local-only
    # salience field below so the fixture is the clean wire shape.
    log.emit_insight(InsightEvent(
        timestamp=_ts(15), code="new_device_cluster", severity="note",
        detail={"count": 3, "window_s": 120},
    ))

    raw = buf.getvalue().splitlines()
    lines: list[str] = []
    for i, line in enumerate(raw):
        obj = json.loads(line)
        obj["ts"] = _canon_ts(i)  # pin timestamp deterministically
        # Drop desktop-local fields (familiarity / salience): the EventLogger
        # stamps them onto the JSONL, but they are not part of the wire
        # vocabulary the fixtures define — the sink strips them before sealing,
        # so the golden fixtures must too.
        for local_only in _LOCAL_ONLY_FIELDS:
            obj.pop(local_only, None)
        if i == 0:  # session_meta: normalise environment-derived fields
            obj["diting_version"] = _FIXTURE_VERSION
            obj["hostname"] = _FIXTURE_HOSTNAME
        lines.append(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    # 16 lan_snapshot (v3 additive): silent desktop LAN/ARP/OUI table sync.
    lines.append(json.dumps({
        "ts": _canon_ts(len(lines)),
        "type": "lan_snapshot",
        "subnet": "192.168.1.0/24",
        "gateway_ip": "192.168.1.1",
        "ssid": "咖啡馆",
        "hosts": [
            {
                "ip": "192.168.1.1",
                "mac": "aa:bb:cc:dd:ee:01",
                "vendor": "Apple, Inc.",
                "device_class": "router",
                "is_gateway": True,
            },
            {
                "ip": "192.168.1.42",
                "mac": "de:ad:be:ef:00:01",
                "vendor": "Apple, Inc.",
                "device_class": "laptop",
                "hostname": "my-mbp.local",
                "bonjour_name": "ccy-MBP",
                "alias": "Work MacBook",
                "trust_state": "confirmed",
                "is_self": True,
            },
        ],
    }, separators=(",", ":"), ensure_ascii=False))
    # 17 desktop_status (v4 additive): silent heartbeat + link/scene/counts.
    lines.append(json.dumps({
        "ts": _canon_ts(len(lines)),
        "type": "desktop_status",
        "online": True,
        "link_state": "associated",
        "scene": "home",
        "lan_count": 2,
        "ble_count": 5,
        "camera_enabled": False,
        "ssid": "咖啡馆",
        "bssid": "aa:bb:cc:dd:ee:01",
        "rssi_dbm": -54,
        "gateway_rtt_ms": 3.2,
        "wan_rtt_ms": 18.4,
        "wan_loss_pct": 0.0,
        "hostname": _FIXTURE_HOSTNAME,
        "daemon_active": False,
        "recent_outages": 0,
    }, separators=(",", ":"), ensure_ascii=False))
    # 18 checkup_result (v4 additive): silent checkup summary.
    lines.append(json.dumps({
        "ts": _canon_ts(len(lines)),
        "type": "checkup_result",
        "ok": True,
        "score": 96,
        "checks": [
            {"id": "link", "status": "ok", "summary": "Gateway 3.2 ms"},
        ],
        "ssid": "咖啡馆",
        "scene": "home",
        "summary": "All checks nominal",
        "cmd_id": "fixture-cmd-0002",
    }, separators=(",", ":"), ensure_ascii=False))
    # 19 command_ack (v4 additive): silent remote command acknowledgement.
    lines.append(json.dumps({
        "ts": _canon_ts(len(lines)),
        "type": "command_ack",
        "cmd_id": "fixture-cmd-0002",
        "cmd": "checkup.run",
        "ok": True,
        "message": "Checkup completed",
    }, separators=(",", ":"), ensure_ascii=False))
    return lines


def _envelope_schema() -> dict[str, Any]:
    from ..protocol._schema_spec import TS_PATTERN
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://diting.dev/companion-protocol/v1/envelope.schema.json",
        "title": "diting companion-protocol relay envelope",
        "type": "object",
        "required": ["v", "ch", "seq", "ts", "n", "ct"],
        "additionalProperties": False,
        "properties": {
            "v": {"type": "integer", "enum": sorted(SUPPORTED_VERSIONS)},
            "ch": {"type": "string", "minLength": 1},
            "seq": {"type": "integer", "minimum": 1},
            "ts": {"type": "string", "pattern": TS_PATTERN},
            "n": {"type": "string", "minLength": 1},
            "ct": {"type": "string", "minLength": 1},
        },
    }


def _pairing_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://diting.dev/companion-protocol/v1/pairing.schema.json",
        "title": "diting companion-protocol pairing payload (decoded form)",
        "description": (
            "The decoded form of the diting-pair:// QR URI. The key_b64 "
            "decodes to a 32-byte secretbox key and never reaches the relay."
        ),
        "type": "object",
        "required": ["version", "channel", "key_b64", "relay_url"],
        "additionalProperties": False,
        "properties": {
            "version": {"type": "integer", "enum": [PROTOCOL_VERSION]},
            "channel": {"type": "string", "minLength": 1},
            "key_b64": {"type": "string", "minLength": 1},
            "relay_url": {"type": "string", "format": "uri"},
            "fingerprint": {"type": ["string", "null"]},
        },
    }


def _apns_trigger_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://diting.dev/companion-protocol/v1/apns-trigger.schema.json",
        "title": "diting companion-protocol APNs trigger (content-free)",
        "type": "object",
        "required": ["ch", "n", "c"],
        "additionalProperties": False,
        "properties": {
            "ch": {"type": "string", "minLength": 1},
            "n": {"type": "integer", "minimum": 1},
            "c": {"type": "string", "enum": sorted(apns.CATEGORIES)},
        },
    }


def _ble_decoder_fixtures() -> dict[str, Any]:
    """Canonical BLE advertisement vectors + expected runtime outputs from
    `diting.decoders.decode_all` and `diting.ble.detect_advertisement`.

    Shared with sibling `diting-mobile` via `scripts/sync_protocol.py` so
    Python and Dart stay byte-for-byte aligned on every BLE protocol.
    """
    from ...ble import BLEDevice, detect_advertisement
    from ...decoders import decode_all

    now = _BASE
    cases: list[dict[str, Any]] = [
        {
            "id": "ibeacon_canonical",
            "vendor_id": 0x004C,
            "manufacturer_hex": (
                "4c000215550e8400e29b41d4a7164466554400000001002ac5"
            ),
        },
        {
            "id": "eddystone_uid",
            "service_uuids": ["FEAA"],
            "service_data": [["FEAA", "00ec00112233445566778899aabbccddeeff0000"]],
        },
        {
            "id": "eddystone_url",
            "service_uuids": ["FEAA"],
            "service_data": [["FEAA", "10eb03" + "example".encode().hex() + "00"]],
        },
        {
            "id": "eddystone_tlm",
            "service_uuids": ["FEAA"],
            "service_data": [["FEAA", "20000c1c16800000004200000190"]],
        },
        {
            "id": "eddystone_eid",
            "service_uuids": ["FEAA"],
            "service_data": [["FEAA", "30" + "00" * 9]],
        },
        {
            "id": "apple_nearby_info_iphone",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c001006271efe0b8af9",
        },
        {
            "id": "apple_find_my_short",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c0012026c02",
        },
        {
            "id": "apple_airtag_unnamed",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c001219" + "00" * 25,
        },
        {
            "id": "apple_find_my_named_airpods",
            "name": "AirPods Pro",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c001219" + "00" * 25,
        },
        {
            "id": "apple_handoff_chained_nearby",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c000c0e01082eb8ce5ae1dbc2dfa97917631006731d54f15038",
        },
        {
            "id": "ms_cdp_device_beacon",
            "vendor_id": 0x0006,
            "manufacturer_hex": "0600010f20220aa053031aa38a734c9c14e7e55300d7e24b2bff811843",
        },
        {
            "id": "ms_swift_pair",
            "vendor_id": 0x0006,
            "manufacturer_hex": "0600030180" + "Surface Pen".encode().hex(),
        },
        {
            "id": "ruuvi_format5",
            "vendor_id": 0x0499,
            "manufacturer_hex": "99040512fc5394c37c0004fffc040cac364200cdcbb8334c884f",
        },
        {
            "id": "xiaomi_huami_frame",
            "vendor_id": 0x038F,
            "vendor": "Anhui Huami Information Technology Co., Ltd.",
            "manufacturer_hex": "8f0342deadbeef",
        },
        {
            "id": "xiaomi_huami_header_only",
            "vendor_id": 0x038F,
            "vendor": "Anhui Huami Information Technology Co., Ltd.",
            "manufacturer_hex": "8f03",
        },
        {
            "id": "generic_manufacturer_polar",
            "vendor_id": 0x006B,
            "vendor": "Polar Electro OY",
            "manufacturer_hex": "6b00a1b2c3",
        },
        {
            "id": "samsung_smarttag",
            "vendor_id": 0x0075,
            "vendor": "Samsung Electronics Co. Ltd.",
            "manufacturer_hex": "750042040101",
            "service_uuids": ["FD5A"],
        },
        {
            "id": "tile_tracker",
            "service_uuids": ["FEED"],
        },
        {
            "id": "apple_airpods_pro_2",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c00071901142020874903000000000000000000000000000000000000",
        },
        {
            "id": "apple_find_my_chained_airpods_pro_2",
            "vendor_id": 0x004C,
            "name": "Chaoyi's AirPods Pro",
            "manufacturer_hex": "4c0012026e03071901142020874903000000000000000000000000000000000000",
        },
        {
            "id": "xiaomi_mibeacon_thermometer2",
            "service_data": [["FE95", "50585b052a665544332211041002"]],
        },
        {
            "id": "google_fast_pair_sony_xm5",
            "service_data": [["FE2C", "d5bc6b"]],
        },
        {
            "id": "google_fast_pair_account_filter",
            "service_data": [["FE2C", "00501122334455"]],
        },
        {
            "id": "bthome_v2_temp_humidity",
            "service_data": [["FCD2", "40015a02ca0903bf13"]],
        },
        {
            "id": "matter_commissioning",
            "service_data": [["FFF6", "00010f0110022000"]],
        },
        {
            "id": "gatt_hid_peripheral",
            "service_uuids": ["1812"],
        },
        {
            "id": "apple_airpods_pro_3",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c00071901272020874903000000000000000000000000000000000000",
        },
        {
            "id": "apple_continuity_0x1c",
            "vendor_id": 0x004C,
            "manufacturer_hex": "4c001c09293bab9ad43c3f3676",
        },
        {
            "id": "aruba_ap_beacon",
            "vendor_id": 0x011B,
            "vendor": "Hewlett Packard Enterprise",
            "manufacturer_hex": "1b0108e52ffd034c201841868301000089440000ff",
        },
        {
            "id": "huawei_fdee_nearby",
            "service_data": [["FDEE", "010203df0c0100016705034bab6464f2900880"]],
        },
        {
            "id": "samsung_continuity_0x42",
            "vendor_id": 0x0075,
            "vendor": "Samsung Electronics Co. Ltd.",
            "manufacturer_hex": "7500420401206f190f0002013f",
        },
        {
            "id": "huami_amazfit_wearable",
            "service_uuids": ["180A", "5A310100-0000-0000-0000-000000000000"],
        },
        {
            "id": "xiaomi_hyperos_fd2d",
            "service_data": [["FD2D", "010141003f0734b97747b9375f5fffc8"]],
        },
        {
            "id": "bose_audio_febe",
            "vendor_id": 0x009E,
            "service_uuids": ["FEBE"],
            "manufacturer_hex": "9e000043067ccba536affc",
        },
        {
            "id": "marshall_audio_fccd",
            "vendor_id": 0x065A,
            "service_uuids": ["FCCD"],
            "manufacturer_hex": "5a061500505e5ccf73c200",
        },
        {
            "id": "sony_audio_fd2a",
            "vendor_id": 0x012D,
            "service_uuids": ["FD2A"],
            "manufacturer_hex": "2d01130001a65b0f0012",
        },
        {
            "id": "garmin_wearable",
            "vendor_id": 0x0087,
            "manufacturer_hex": "87001223",
        },
        {
            "id": "oppo_nearby",
            "vendor_id": 0x079A,
            "manufacturer_hex": "9a07af302b1488004c264000000000a59641164d08",
        },
    ]

    vectors: list[dict[str, Any]] = []
    for spec in cases:
        svc_uuids = tuple(spec.get("service_uuids", ()))
        svc_data = tuple((k, v) for k, v in spec.get("service_data", ()))
        dev = BLEDevice(
            identifier="00000000-0000-0000-0000-000000000001",
            name=spec.get("name"),
            vendor=spec.get("vendor"),
            vendor_id=spec.get("vendor_id"),
            services=svc_uuids,
            rssi_dbm=-60,
            is_connectable=True,
            first_seen=now,
            last_seen=now,
            ad_count=1,
            manufacturer_hex=spec.get("manufacturer_hex"),
            service_data=svc_data,
        )
        raw_obj: dict[str, Any] = {
            "name": spec.get("name"),
            "manufacturer_id": spec.get("vendor_id"),
            "manufacturer_hex": spec.get("manufacturer_hex"),
            "service_uuids": list(svc_uuids),
            "service_data": {k: v for k, v in svc_data},
        }
        detected_type, detected_class = detect_advertisement(raw_obj)
        vectors.append({
            "id": spec["id"],
            "input": {
                "name": spec.get("name"),
                "vendor": spec.get("vendor"),
                "vendor_id": spec.get("vendor_id"),
                "manufacturer_hex": spec.get("manufacturer_hex"),
                "service_uuids": list(svc_uuids),
                "service_data": [[k, v] for k, v in svc_data],
            },
            "expected": {
                "decoded": decode_all(dev),
                "type": detected_type,
                "device_class": detected_class,
            },
        })

    return {
        "schema_version": 1,
        "generated_by": "diting.companion.protocol._generate",
        "vectors": vectors,
    }


def _dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def generate(base_dir: Path) -> dict[str, str]:
    """Write all artifacts under ``base_dir`` and return the manifest
    artifact->sha256 map. Output is reproducible on any host."""
    (base_dir / "schema").mkdir(parents=True, exist_ok=True)
    (base_dir / "fixtures").mkdir(parents=True, exist_ok=True)

    files: dict[str, str] = {
        "schema/event.schema.json": _dumps(build_json_schema()),
        "schema/envelope.schema.json": _dumps(_envelope_schema()),
        "schema/pairing.schema.json": _dumps(_pairing_schema()),
        "schema/apns-trigger.schema.json": _dumps(_apns_trigger_schema()),
        "schema/command.schema.json": _dumps(build_command_schema()),
        "schema/media.schema.json": _dumps(build_media_schema()),
        "fixtures/events.jsonl": "\n".join(_emit_event_lines()) + "\n",
    }

    # Example pairing URI + APNs trigger, deterministic.
    demo_key = pairing.encode_key(bytes(range(32)))
    pair_uri = pairing.encode_pairing(pairing.PairingPayload(
        version=PROTOCOL_VERSION, channel="demo-channel",
        key_b64=demo_key, relay_url="https://relay.diting.dev",
    ))
    # Sealed-envelope fixture: a known event sealed with a fixed key +
    # fixed nonce so a consumer (diting-mobile, Dart) can prove its
    # secretbox open() interops with this producer's seal(). Deterministic
    # by construction — NOT how production sealing works (random nonce).
    from ..crypto import seal_event
    sealed_event = {
        "ts": "2026-05-20T12:00:01+08:00",
        "type": "link_state",
        "state": "associated",
        "ssid": "咖啡馆",
        "bssid": "aa:bb:cc:dd:ee:01",
    }
    sealed_key = bytes(range(32))
    sealed_envelope = seal_event(
        sealed_key,
        channel="demo-channel",
        seq=1,
        ts="2026-05-20T12:00:01+08:00",
        payload=sealed_event,
        nonce=bytes(24),  # fixed nonce — fixture determinism only
    )
    files["fixtures/sealed-envelope.json"] = _dumps({
        "key_b64": pairing.encode_key(sealed_key),
        "event": sealed_event,
        "envelope": sealed_envelope,
    })
    # Sealed command + media fixtures: the v3 non-event message classes,
    # sealed with the same fixed key + fixed nonce so the mobile consumer
    # can prove its open() interops. Deterministic by construction — NOT how
    # production sealing works (random nonce).
    from ..crypto import seal_command, seal_media
    sealed_command_payload = {
        "cmd": "camera.start",
        "cmd_id": "fixture-cmd-0001",
        "exp": "2026-05-20T12:00:31+08:00",
        "args": {"interval_s": 1.5, "width": 1280, "height": 720, "quality": 0.6},
    }
    sealed_command_envelope = seal_command(
        sealed_key,
        channel="demo-channel",
        seq=1,
        ts="2026-05-20T12:00:01+08:00",
        command=sealed_command_payload,
        nonce=bytes(24),  # fixed nonce — fixture determinism only
    )
    files["fixtures/sealed-command.json"] = _dumps({
        "key_b64": pairing.encode_key(sealed_key),
        "command": sealed_command_payload,
        "envelope": sealed_command_envelope,
    })
    sealed_media_payload = {
        "fmt": "jpeg",
        "w": 1280,
        "h": 720,
        "seq": 1,
        # A tiny stand-in for the JPEG bytes; the fixture proves the seal
        # shape, not image decoding.
        "b64": base64.b64encode(b"\xff\xd8\xff\xe0fixture-jpeg\xff\xd9").decode("ascii"),
    }
    sealed_media_envelope = seal_media(
        sealed_key,
        channel="demo-channel",
        seq=1,
        ts="2026-05-20T12:00:02+08:00",
        frame=sealed_media_payload,
        nonce=bytes(24),  # fixed nonce — fixture determinism only
    )
    files["fixtures/sealed-media.json"] = _dumps({
        "key_b64": pairing.encode_key(sealed_key),
        "media": sealed_media_payload,
        "envelope": sealed_media_envelope,
    })
    files["fixtures/pairing.txt"] = pair_uri + "\n"
    files["fixtures/apns-trigger.json"] = _dumps(
        apns.build_trigger(channel="demo-channel", count=3, category="ble")
    )
    # Cross-repo conformance: the consumer must derive the same relay
    # bearer from the same key. token_hash is what the relay stores.
    demo_token = auth.derive_relay_token(bytes(range(32)))
    files["fixtures/relay-auth.json"] = _dumps({
        "channel": "demo-channel",
        "key_b64": demo_key,
        "token": demo_token,
        "token_hash": auth.token_hash(demo_token),
    })
    files["fixtures/ble-decoder-fixtures.json"] = _dumps(_ble_decoder_fixtures())

    manifest_hashes: dict[str, str] = {}
    for rel, content in files.items():
        data = content.encode("utf-8")
        (base_dir / rel).write_bytes(data)
        manifest_hashes[rel] = hashlib.sha256(data).hexdigest()

    manifest = {
        "protocol_version": PROTOCOL_VERSION,
        "generated_by": "diting.companion.protocol._generate",
        "artifacts": manifest_hashes,
    }
    (base_dir / "manifest.json").write_bytes(_dumps(manifest).encode("utf-8"))
    return manifest_hashes


def main() -> None:
    base = Path(__file__).resolve().parent
    hashes = generate(base)
    print(f"wrote {len(hashes)} artifacts to {base}")
    for rel, digest in hashes.items():
        print(f"  {digest[:12]}  {rel}")


if __name__ == "__main__":
    main()
