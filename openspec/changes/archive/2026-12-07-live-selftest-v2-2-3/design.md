# Design: Live self-test fixes (v2.2.3)

## 1. Helper-owned Wi-Fi connection identity

- `WiFiScan.swift`:
  - In `ScanWorker.emitCurrentScan`, add optional `"ssid"`, `"bssid"`, and
    `"channel"` keys to `ifaceMeta` when non-nil (additive fields on the
    existing `interface` object; older Python consumers ignore unknown keys).
  - Add a `connection` subcommand (`runConnectionAndDumpJSON`) using the same
    LaunchServices outer/inner `open -n` hop (`DITING_CONN_VIA_LAUNCH=1` /
    `DITING_CONN_OUT`) and `CLLocationManager` registration flow as `scan`,
    reading `iface.ssid()`, `iface.bssid()`, `iface.countryCode()`,
    `iface.hardwareAddress()`, and `iface.wlanChannel()` without invoking
    `scanForNetworks`. Retries up to 6 × 250 ms when associated (`wlanChannel() != nil`)
    and `bssid()` is still redacted so cold `locationd` registration settles.
- `src/diting/_helper.py`:
  - Normalize `ssid` (`sanitize_text`) and `bssid` (`normalize_bssid`) inside
    `scan_with_error` interface metadata.
  - Add `connection_identity(binary, timeout=6.0) -> dict` invoking
    `<binary> connection` and returning `{}` gracefully on non-zero exit
    (including exit 64 from older helpers).
- `src/diting/macos_backend.py`:
  - In `get_connection()`, when both direct CoreWLAN and `SCDynamicStore`
    return no `ssid`/`bssid`:
    - If `self._helper_iface_meta` lacks a matching `bssid` (or its cached
      `channel` differs from current `ch_num`) and `self._helper_path` is set
      and no probe ran in the last 10 seconds, invoke
      `_helper.connection_identity(self._helper_path)` and update
      `self._helper_iface_meta`.
    - Populate `ssid`, `bssid`, and `country_code` from
      `self._helper_iface_meta` when the cached channel matches (or is absent).
  - In `permission_state()`, treat a populated `self._helper_iface_meta.get("bssid")`
    (after refreshing via `connection_identity` once if not yet probed) as
    `"granted"`.
  - Update `_denied_hint()` (EN & ZH) to point users to `diting setup` /
    `diting-tianer.app`.

## 2. Connection panel spacing & conditional footnote

- Widen `ConnectionPanel` label padding from `11` to `13` cells so 11-cell
  `IP / Router` keeps a clean 2-cell gap before the IPv4 address.
- Only render the `* Tx and Max use different CoreWLAN APIs and may diverge.`
  footnote when BOTH `tx_rate_mbps` and `max_link_speed_mbps` are shown
  (`tx_rate_mbps <= max_link_speed_mbps`), matching `_tx_max_row_value`.

## 3. Events ordering & startup census folding

- In `BLEPoller._tick`:
  - Tag bonded peripherals discovered during the initial launch window with
    `at_launch=at_launch` (not hardcoded `False`) so they do not split the
    startup census banner into multiple fragments.
  - Sort newly graduated `BLEDeviceSeenEvent`s emitted in the same tick by
    `timestamp` ascending.
- In `src/diting/tui/app.py`:
  - In `_group_consecutive_ble_seen`, compute `earliest = min(run, key=lambda e: e.timestamp)`
    and `latest = max(run, key=lambda e: e.timestamp)` so the `→ HH:MM:SS`
    suffix never goes backwards; omit the `→ HH:MM:SS` suffix when both format
    to the same second.
  - In `EventsScreen`, keep the at-launch census folded cleanly without
    fragmenting across interspersed launch-window events.

## 4. `diting scan` human output & `diting capture` positional name

- In `src/diting/cli/sensors_cmd.py` (human output only; `--json` untouched):
  - Sort Wi-Fi rows by RSSI descending, show `(hidden)` when SSID is absent,
    and append compact channel/band (`ch 60  5 GHz`).
  - Sort BLE rows by connected-first then RSSI descending, and display decoded
    human identity (`name` or compact `vendor · type/device_class` or `vendor`
    or short identifier) instead of raw 36-char CoreBluetooth UUIDs.
- In `src/diting/cli/capture_cmd.py`:
  - For `status`, `stop`, and `tail`, if `--name` is omitted and a single
    non-flag positional token remains, accept it as the session name.

## 5. Real-world BLE decoding & display polish

- `src/diting/decoders/apple_continuity.py`:
  - Classify single-battery Apple Proximity models (`AirPods Max`,
    `AirPods Max (USB-C)`, `Powerbeats3`, `BeatsX`, `Beats Solo3`,
    `Beats Studio3`, `Beats Solo Pro`, `Beats Flex`, `Beats Studio Pro`,
    `Beats Solo 4`). For these models, emit `apple_proximity.battery_pct` (and
    `apple_proximity.charging`) instead of bogus 0% right/case fields.
- `src/diting/decoders/xiaomi.py` & `src/diting/ble.py`:
  - Decode Xiaomi `0xFCC0` service data when it carries a valid length-prefixed
    printable UTF-8 device name (e.g. `Xiaomi 15`), exposing
    `xiaomi.service_uuid`, `xiaomi.device_name`, and `xiaomi.payload_hex`, and
    surfacing the decoded model name in `ble.py` when `d.name` is absent.
- `src/diting/ble.py` & `src/diting/tui/app.py`:
  - Change `^Printer[_\d]` vendor match from `"Printer (unknown)"` to
    `"Printer"`.
  - In `_ble_closest_line`, use `_short_vendor` and fall back to `type` /
    `device_class` so unnamed `iPhone` / `AirPlay target` devices display as
    `iPhone (Apple)` rather than bare `Apple, Inc.`.
  - In `_ble_services_summary`, skip raw 128-bit UUIDs that already mapped to
    `d.vendor` via `_SERVICE_128_VENDORS` (e.g. Huami `5A310100-...`) and keep
    `Device Information` compact (`Device Info` in EN / `设备信息` in ZH).

## 6. `diting checkup` ZH localization & enterprise multi-BSSID filter

- `src/diting/camera_checkup.py`:
  - Add a co-located multi-SSID AP filter in `run_room_checkup`: if a hidden
    BSSID shares its 5-octet + upper-nibble physical-AP prefix (first 11 hex
    digits of normalized BSSID) and channel with ≥ 2 distinct named SSIDs in
    the same scan, treat it as a co-located enterprise/mesh VAP rather than a
    standalone hidden spy-camera AP. Keep `assess_wifi_ap_spycam(ap)` single-AP
    behaviour unchanged for unit clarity and backwards compatibility.
- `src/diting/cli/checkup_cmd.py` & `src/diting/i18n.py`:
  - Translate human-readable `checkup` reasons and timeout/unavailable notes
    under `--lang zh` while preserving stable English strings in `--json`.
