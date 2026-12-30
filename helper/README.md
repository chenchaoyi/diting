<sub>**English** · [中文](../docs/zh/HELPER.md)</sub>

# diting.app (macOS Menu Bar & TCC Sensor Bundle)

A unified native Cocoa / SwiftUI `.app` (`CFBundleIdentifier = dev.ccy.diting.desktop`, executable `diting-app`) that plays two tightly related roles:

1. **Lightweight macOS Menu Bar control center (`NSStatusItem`)** — ambient `408 pt` dark-instrument popover showing instant in-process Wi-Fi + `kqueue`-synced gateway / WAN health, 7-day stability score & sparkline, inline 4-plane Room Privacy & Router Checkup drawer, inline QR phone pairing for `diting-mobile`, `diting daemon` & **Auto-start** Login Item toggles, remote camera privacy switch, and one-click engineer `TUI` launcher.
2. **macOS TCC permission owner & headless sensor sidecar** — holds **Location Services**, **Bluetooth**, **Camera**, and **Notifications** TCC grants once so `diting` (CLI, TUI, and `diting daemon`) can read unredacted Wi-Fi SSIDs/BSSIDs, stream raw CoreBluetooth advertisements, post `diting`-branded notifications, and run opt-in remote camera check-ins.

> **Spec**: subprocess contracts, schema integers, and TCC exit-code signalling are specified in [`openspec/specs/macos-helper/spec.md`](../openspec/specs/macos-helper/spec.md).

## Why a `.app` bundle is required

On macOS 14.4+, CoreWLAN redacts `ssid()` and `bssid()` to `nil` unless the calling process belongs to an `.app` bundle granted Location Services, and CoreBluetooth refuses to power on `CBCentralManager` without `NSBluetoothAlwaysUsageDescription`. Plain CLI binaries started from a terminal cannot obtain either grant. Registering one signed `.app` bundle with macOS TCC — and invoking its headless subcommands from Python — unlocks full sensor data across CLI, TUI, Daemon, and Menu Bar under one set of user-approved permissions.

## Build & sign

Requires Swift 5.9+ (Xcode Command Line Tools or Xcode on macOS 13+).

```bash
make helper
# or directly:
cd helper && ./build.sh
```

`build.sh` produces `helper/diting.app` (`DITING_HELPER_UNIVERSAL=1` builds a `arm64 + x86_64` universal2 Mach-O for release tarballs). `scripts/resolve_sign_id.py` automatically signs with an installed `"Developer ID Application: ..."` identity under Hardened Runtime (`helper/diting.entitlements`), preserving TCC grants across rebuilds and upgrades; pass `DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-` to force ad-hoc signing on contributor machines without a Developer ID certificate.

## Launch & grant permissions

```bash
open helper/diting.app
# or via the CLI orchestrator:
uv run diting setup
```

Launching `diting.app` parks the `diting` icon in the macOS Menu Bar and steps through missing TCC grants one prompt at a time (Location Services → Bluetooth → Notifications; Camera stays untouched until you explicitly opt in to remote camera).

## Discovery order (`src/diting/_helper.py:find_helper`)

At every search tier, `diting` prefers `diting.app` (`Contents/MacOS/diting-app`) and falls back seamlessly to legacy `diting-tianer.app` installations:

1. `DITING_HELPER` environment variable (explicit path to `.app` bundle or Mach-O binary)
2. `<repo>/helper/diting.app` (fallback `helper/diting-tianer.app`) — ensures `uv run diting` in a source checkout always picks up your local `make helper` build
3. `/Applications/diting.app` (fallback `/Applications/diting-tianer.app`) — Homebrew Cask location (`brew install --cask chenchaoyi/tap/diting`)
4. `~/Applications/diting.app` (fallback `~/Applications/diting-tianer.app`)
5. `~/Library/Application Support/diting/diting.app` (fallback `diting-tianer.app`) — standalone `curl` installer location

## Menu Bar mode & headless CLI subcommands in one binary

```bash
diting-app                         # GUI: single-instance Menu Bar popover + TCC onboarding (flock on ~/.diting/menubar.lock)
diting-app scan                    # CLI: print one CoreWLAN scan JSON document (schema 3 + 802.11 IEs) via LaunchServices handoff
diting-app connection              # CLI: print current associated interface SSID / BSSID / channel / country JSON
diting-app associate               # CLI: join an SSID using Touch ID / Keychain or native macOS credential prompt
diting-app ble-scan                # CLI: stream CoreBluetooth schema-4 advertisements + connected snapshots as JSONL until SIGTERM
diting-app camsnap                 # CLI: capture one opt-in JPEG frame JSON ({fmt, w, h, b64})
diting-app camstream               # CLI: stream opt-in JPEG frames as JSONL while camera session is active
diting-app notify --title T --body B   # CLI: post a UNUserNotificationCenter alert carrying the diting app icon
diting-app location-status         # CLI: read-only Location TCC probe (exit 0 authorized, 3 denied, 4 not_determined, 5 restricted)
diting-app bluetooth-authorization # CLI: read-only Bluetooth TCC authorization probe (same exit-code contract)
diting-app bluetooth-status        # CLI: verify CBCentralManager reaches .poweredOn (exit 0)
diting-app notification-status     # CLI: read-only UNUserNotificationCenter authorization probe
```

Headless subcommands bypass the Menu Bar single-instance lock so the Menu Bar popover, `diting daemon`, `diting` TUI, and one-shot `diting scan` commands execute concurrently without contention.

## Declared `Info.plist` TCC usage keys

- `NSLocationUsageDescription` / `NSLocationWhenInUseUsageDescription` — unredacted Wi-Fi SSID & BSSID in CoreWLAN scans.
- `NSBluetoothAlwaysUsageDescription` — CoreBluetooth `CBCentralManager` scanning and connected-peripheral enumeration.
- `NSCameraUsageDescription` — opt-in operator-initiated remote camera snapshot/stream for paired `diting-mobile` (disabled by default).
- `UNUserNotificationCenter` — native anomaly and sentinel banners (`notify` subcommand).

## `ble-scan` JSONL output contract

One JSON object per line, interleaving three row shapes:

1. **Schema-4 raw advertisement row** — forwards raw CoreBluetooth fields (`id`, `name`, `rssi_dbm`, `is_connectable`, `service_uuids`, `manufacturer_id`, `manufacturer_hex`, `service_data`, `tx_power_dbm`, `solicited_service_uuids`, `overflow_service_uuids`) so Python's `diting.ble.detect_advertisement()` and `diting.decoders` remain the single source of truth for protocol classification:
   ```json
   {
     "ts": "2026-05-06T12:34:56.789Z",
     "id": "550E8400-E29B-41D4-A716-446655440000",
     "name": "AirPods Pro",
     "rssi_dbm": -52,
     "is_connectable": true,
     "service_uuids": ["180D", "1812"],
     "manufacturer_id": 76,
     "manufacturer_hex": "4c0010051118a391",
     "service_data": {"FEAA": "10aa00abcdef"},
     "tx_power_dbm": -22
   }
   ```
2. **Connected-peripheral row** (emitted every ~5 s via `retrieveConnectedPeripherals`, without invasive `readRSSI()` polling):
   ```json
   {"ts": "2026-05-06T12:34:56.789Z", "connected": true, "id": "AA000000-...", "name": "Magic Keyboard", "service_uuids": ["1812", "180F"]}
   ```
3. **Connected-snapshot sentinel** (marks the end of each connected batch so Python prunes disconnected accessories deterministically):
   ```json
   {"ts": "2026-05-06T12:34:56.789Z", "connected_snapshot": true, "count": 1, "ids": ["AA000000-..."]}
   ```

On Bluetooth TCC denial, `ble-scan` prints `{"error": "..."}` and exits with code `3`.

## Wi-Fi `scan` beacon IE fields

Each network row in `diting-app scan` (schema `3`) includes five optional 802.11 Information Element fields whenever broadcast by the AP:

| Field | 802.11 IE | Meaning |
|---|---|---|
| `bss_load_pct` | Element ID 11 (BSS Load) | Channel utilization normalized to `0..100`% |
| `bss_station_count` | Element ID 11 (BSS Load) | Associated station count (`uint16` LE) |
| `supports_802_11r` | Element ID 54 (Mobility Domain) | Fast BSS Transition (802.11r) support |
| `supports_802_11k` | Element ID 70 (RM Enabled Capabilities) | Radio Resource Measurement (802.11k) support |
| `supports_802_11v` | Element ID 127 bit 19 (Extended Capabilities) | BSS Transition Management (802.11v) support |
