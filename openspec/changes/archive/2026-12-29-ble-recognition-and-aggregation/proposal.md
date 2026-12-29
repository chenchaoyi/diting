# Proposal: BLE recognition, multi-packet integrity, and anti-overmerge aggregation

## Why

Live office captures of `diting v2.3.4` alongside a full BLE stack audit uncovered concrete recognition and aggregation failures:

1. **Multi-packet overwrite & weak classification**: `_build_device()` replaces `services`, `service_data`, `solicited_service_uuids`, and `overflow_service_uuids` instead of unioning/merging them, drops duplicate service UUIDs uncleaned (`('FFF0', 'FFF1', 'FFF0')`), lets Shortened Local Names overwrite Complete Local Names, runs `detect_advertisement()` on unmerged per-packet dicts, and lets generic frames downgrade already-resolved device models. Over 60% of real office BLE rows (AirPods 3/4, Windows Desktop CDP beacons, AirTags, SmartTags, Bose/JBL/Huawei/Honor/Sennheiser/SwitchBot/BTHome/Matter/HID devices) carry `device_class=None` or cryptic `"MS device beacon"` labels.
2. **Severe aggregation errors**:
   - `merge_for_display()` blindly collapses concurrently active distinct Windows PCs (`MS device beacon (merged 12)`) and distinct Find My devices (`Find My target (merged 13)`) into single rows because it ignores concurrent overlapping lifespans, distinct cryptographic discriminators (`ms_cdp.device_hash`, `nearby_info.appleid_hash`, `find_my.key_fragment`), and service-UUID Jaccard overlap.
   - Personalized same-name peripherals (e.g., left/right earbuds and charging case of `Chaoyi's AirPods Pro` at `-35 dBm` vs `-46 dBm`) split into duplicate rows at 11 dB separation, and connected + advertising dedup in `merge_for_display()` is dead code in `BLEPoller._snapshot_loop()`.
   - `service_data_identity()` (e.g., MiBeacon embedded MAC) is ignored during display merging and transition clustering, and `_fold_cluster()` flips the representative identifier on ±1 dB jitter, wiping `BLEHistory` sparklines and TUI cursor selection.
3. **Presence gate & familiarity/threat defects**:
   - Anonymous single-packet ghosts graduate to `BLEDeviceSeenEvent` after 5 s simply by sitting idle inside the 30 s TTL window, producing `seen_for_seconds: 0.0` churn.
   - `BLEPoller` never emits `BLEDeviceLeftEvent` when a connected peripheral disconnects, and never allows re-arrival events after disconnect.
   - Coarse `ble:vg:<vendor>` familiarity keys produce `stable_id`s that trigger false-positive `follows_you` threats across unrelated strangers' phones, while unnamed Apple AirTags (`familiarity=None`) are invisible to `follows_you`.
4. **Decoder & BLE detail modal gaps**:
   - `bthome.py` truncates frames on missing v2 object IDs; `mibeacon.py` omits plaintext sensor objects; `eddystone.py` omits Google FMDN (`0x40`/`0x41`); `huawei.py` ignores CID `0x027D`; `ibeacon.py` misses compound Continuity frames; `apple_continuity.py` lacks `0x06` HomeKit / `0x09` AirPlay Target decoders and recent Beats models.
   - `BLEDetailScreen` treats AD `0x0A` 0 m antenna Tx Power as 1 m calibrated RSSI (~100× distance error), freezes after opening instead of live-updating, shows empty `Manufacturer data` headers on service-data-only rows, and `BLEHistory.record()` appends duplicate stale timestamps every 2 s.
   - Diagnostics double-count `Categories`, disagree with Row #1 (`Closest` uses raw RSSI while list sorts by `rssi_smooth`), show identical OUI prefixes for connected peripheral IDs, repeat vendor prefixes in event lines (`HUAWEI · Huawei Nearby`), and BLE view lacks `s` sort cycling.

## What Changes

- Upgrade `_build_device()` to union/deduplicate UUID lists, dict-merge `service_data`, preserve Complete over Shortened local names, run `detect_advertisement()` on merged fields with specificity preservation, normalize vendor/Govee overrides, and enrich `BLEDevice.device_class` and human-friendly `type` (e.g., Windows Desktop/Laptop from Microsoft CDP, `Audio` for AirPods/Beats, `Tracker` for AirTag/SmartTag/Tile/Chipolo/FMDN) without breaking any existing `ble-decoder-fixtures.json` golden vectors.
- Overhaul `merge_for_display()` and `BLEPoller` clustering with authoritative identity fusion (`service_data_identity`, `ruuvi.mac`, iBeacon tuple), concurrent-activity and discriminator anti-overmerge guards, service-UUID Jaccard parity, wider RSSI tolerance for exact personalized names, sticky representative identifiers, and connected-vs-advertising deduplication.
- Fix `BLEPoller._detect_transitions()` presence gate to require actual observed span `(dev.last_seen - dev.first_seen) >= presence_gate_s`, emit `BLEDeviceLeftEvent` on connected-peripheral disconnect, and refresh cluster metadata.
- Suppress `stable_id` for coarse `ble:vg:` vendor-group keys, prefer static decoded identities in `familiarity_key()`, and track separated personal trackers across epochs in `ThreatEngine`.
- Expand BLE decoders (`bthome`, `mibeacon`, `eddystone`, `huawei`, `ibeacon`, `apple_continuity`, `microsoft_cdp`) and brand detections while preserving 100% `ble-decoder-fixtures.json` conformance.
- Fix `BLEDetailScreen` distance estimation (`tx_power - 41` for AD `0x0A`, or `ibeacon.tx_power`), live refresh, duplicate `BLEHistory` samples, BLE diagnostics/category single-counting, connected ID display, event vendor-prefix deduplication, and add BLE `s` sort cycling (`RSSI → last seen → vendor → name`).

## Capabilities

### Modified Capabilities
- `bluetooth-scanning`: Multi-packet merging, enriched device classes & brand detections, anti-overmerge clustering, presence gate span check, connected-disconnect lifecycle, and BLE sort cycling.
- `ble-decoders`: Expanded BTHome v2 objects, MiBeacon plaintext objects, Google FMDN (`FEAA 0x40/0x41`), Huawei CID `0x027D`, compound iBeacon TLV walk, Apple HomeKit/AirPlay decoders, and Swift Pair CoD offset handling.
- `ble-detail-modal`: Accurate AD `0x0A` / iBeacon distance estimation, live refresh on BLE ticks, clean service-data-only rendering, normalized UUID labels, and deduplicated RSSI history.
- `familiarity-store`: Static decoded sub-identity preference and exclusion of coarse `ble:vg:` keys from `stable_id`.
- `threats`: Exclude coarse vendor-group keys from `follows_you` and track separated personal trackers (AirTag/SmartTag/Tile/Chipolo/FMDN) across location epochs.
