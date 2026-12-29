# Design: BLE recognition, multi-packet integrity, and anti-overmerge aggregation

## Cross-repo compatibility invariant

`src/diting/companion/protocol/fixtures/ble-decoder-fixtures.json` is vendored into `diting-mobile` and checked by `tests/test_decoders.py::test_ble_decoder_fixtures`. All 29 existing golden vectors assert exact `decode_all()` and `detect_advertisement()` outputs.

To improve real-world Desktop recognition without causing cross-repo protocol drift:
1. New decoder support is strictly additive: new object IDs (`bthome.py`), plaintext MiBeacon objects only when trailing bytes exist beyond header (`mibeacon.py`), Google FMDN frames `0x40`/`0x41` (`eddystone.py`), Huawei CID `0x027D` (`huawei.py`), Apple HomeKit `0x06` / AirPlay Target `0x09` (`apple_continuity.py`), and newly handled brand CIDs/UUIDs in `detect_advertisement()`.
2. Enriching `BLEDevice.device_class` (e.g., `Audio` for AirPods/Beats, `Computer` for Windows Desktop/Laptop, `Tracker` for AirTag/SmartTag/Tile/Chipolo/FMDN, `Peripheral` for HID, `Sensor` for BTHome/Qingping, `Smart Home` for Matter/SwitchBot) and promoting decoded human types (`ms_cdp.device_type_name`, `swift_pair.model`) happens inside `_build_device()` via `_enrich_ble_classification()`, keeping `detect_advertisement()` golden vectors intact.

## Multi-packet merging (`_build_device`)

- `services`, `solicited_service_uuids`, and `overflow_service_uuids` are deduplicated and unioned with `prior` in first-seen order (normalized case comparison for dedup while preserving display string).
- `service_data` is merged as an ordered dict keyed by normalized 16-bit/128-bit UUID so alternating `FE95`/`FCC0` or Eddystone UID/URL/TLM packets retain all keys.
- `name` keeps a longer prefix-matching Complete Local Name over a Shortened Local Name, and prefers a real name over an ephemeral rotating token.
- `detect_advertisement()` runs on a merged dictionary carrying merged `manufacturer_id`, `manufacturer_hex`, `service_uuids`, `service_data`, and `name`. Type specificity ranking ensures specific hardware models (`AirPods Pro 2`, `Sony WH-1000XM5`, `Mijia Thermometer 2`, `Windows Desktop`) are never downgraded by generic frames (`Find My target`, `Apple Continuity`, `Xiaomi HyperOS`, `MS device beacon`).

## Anti-overmerge aggregation (`merge_for_display` & `BLEPoller`)

1. **Authoritative identity fusion first (RSSI-independent, before unmergeable)**:
   - Group devices sharing `service_data_identity()` (e.g., `mibeacon:<mac>`), `ruuvi.mac`, or `ibeacon:<uuid>:<major>:<minor>`.
   - Non-Apple identical `manufacturer_hex` (`len >= 8`, `2 <= count <= _PAYLOAD_FUSE_MAX_ACTIVE`) fuses even when one advert carries `name` and another omits it.
2. **Personalized same-name collapse**:
   - Devices sharing the same `vendor_id` and identical non-empty, non-ephemeral `name` collapse within `±25 dB` (unifying left/right earbuds and charging case).
3. **Concurrent-activity & discriminator anti-overmerge guard for unnamed RSSI bucketing**:
   - Two unnamed devices (`name is None`) MUST NOT merge via the RSSI window when:
     - Their active advertising spans overlap by `>= 2.0 s` (`min(a.last_seen, b.last_seen) - max(a.first_seen, b.first_seen) >= 2.0`) with both observed multiple times (`ad_count >= 2`), proving two distinct radios transmitting simultaneously rather than a sequential RPA rotation; OR
     - Both expose a per-device payload discriminator (`ms_cdp` `device_hash`, `nearby_info` `appleid_hash`, `find_my` 25-byte `key_fragment`) and those discriminators differ; OR
     - Their `services` fail the Jaccard `>= 0.5` overlap check.
4. **Sticky representative ID**:
   - `_fold_cluster()` picks the earliest `first_seen` member's `identifier` (with deterministic tie-break) so `BLEHistory` and TUI selection do not churn on ±1 dB RSSI jitter, while preserving the strongest member's `rssi_dbm`/`rssi_smooth`, most specific `type`/`device_class`/`name`, unioned UUIDs/service data, OR'd `is_connectable`, and coalesced `tx_power_dbm`.
5. **Connected + Advertising dedup**:
   - `BLEPoller._snapshot_loop()` suppresses advertising entries whose normalized name matches a connected peripheral (carrying over live RSSI/decoded context onto the advertising suppression check cleanly without breaking connected-row tests).

## Presence gate & transition lifecycle

- Anonymous adverts (`name is None`, `presence_gate_s > 0`) graduate when `(dev.last_seen - dev.first_seen).total_seconds() >= self._presence_gate_s`, eliminating single-packet `seen_for_seconds: 0.0` ghosts.
- Connected peripherals tracked in `_connected_seen`: when a previously seen connected ID disappears from `self._connected`, `BLEPoller` emits `BLEDeviceLeftEvent` and clears it from `_seen_identifiers` so a reconnect fires a fresh `BLEDeviceSeenEvent`.

## Familiarity, `stable_id`, and `ThreatEngine`

- `familiarity_key("ble", ...)` prefers static decoded tokens (`mibeacon:<mac>`, `ruuvi:<mac>`, `ibeacon:<uuid>:<major>:<minor>`, `eddystone:<ns>:<inst>`) before raw `manufacturer_hex`.
- `event_log.py` skips emitting `stable_id` when `key.startswith("ble:vg:")` so coarse vendor-group familiarity never feeds `ThreatEngine.follows_you`.
- `ThreatEngine` tracks separated personal trackers (`AirTag`, `SmartTag`, `Tile`, `Chipolo`, `Google Find My tracker`) across location epochs even when Apple `0x004C` omits `familiarity`.

## TUI & Modal polish

- `BLEDetailScreen` computes distance using `ibeacon.tx_power` when available, else `d.tx_power_dbm - 41` when `d.tx_power_dbm >= -20` (converting AD `0x0A` 0 m Tx Power to 1 m reference RSSI).
- `_consume_ble_events` refreshes an open `BLEDetailScreen`; `BLEHistory.record()` skips duplicate timestamps; `_ble_categories_line()` counts each device once using its primary class; `_ble_closest_line()` ranks by `rssi_smooth`; connected `id` displays the trailing 8 chars; event lines omit redundant vendor prefixes (`Bose · Bose audio` → `Bose audio`); BLE view supports `s` sort cycling (`rssi → seen → vendor → name`).
