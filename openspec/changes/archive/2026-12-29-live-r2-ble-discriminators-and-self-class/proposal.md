# Proposal: Round 2 Live Fixes — Apple Continuity Discriminators, Service-UUID Detail Guard, and Local Mac Self-Class

## Why
Live Round 2 verification in a dense office environment (195+ BLE devices, corporate Wi-Fi with mDNS filtered) surfaced three remaining real-world accuracy issues:
1. `merge_for_display()` still collapsed distinct office Apple devices (`Find My target (merged 10)`, `Apple Proximity (merged 4/5)`, `AirPlay target (merged 3)`) because `_ble_discriminator()` did not extract Apple Continuity `0x09` (AirPlay IPv4+seed), `0x16` (8-byte Proximity auth token), or `0x07` (Proximity Pairing payload), and short 2-byte `Find My target` (`0x12`, `len < 25`) has zero per-device identity yet was fuzzy-merged by RSSI.
2. `BLEDetailScreen` still rendered an empty `Manufacturer data / (no manufacturer-specific data)` section for devices identified purely via GATT service UUIDs (e.g. Huami / Amazfit `5A310100-...`) when `d.service_data` was empty.
3. On corporate Wi-Fi where Bonjour/mDNS is absent, `LANInventoryPoller`'s `this Mac` (`is_self`) row left `device_class` blank instead of using macOS's local `hw.model` (`Mac16,7` → `laptop`, `Macmini*` → `desktop`).

## What Changes
- **BLE discriminators & short Find My guard (`src/diting/ble.py`)**: Extract Apple Continuity `0x09`, `0x16`, and `0x07` discriminators in `_ble_discriminator()`, and treat unnamed short 2-byte `Find My target` rows (no `findmy:` key fragment) as unmergeable in `merge_for_display()`.
- **BLE detail empty section guard (`src/diting/tui/detail_modals.py`)**: Suppress the empty `Manufacturer data` section when `d.services` is already populated (`and not d.services`).
- **LAN self-host hardware model fallback (`src/diting/lan.py`)**: Add cached `_local_mac_model()` (via `/usr/sbin/sysctl -n hw.model` on macOS, fail-soft `None`) as fallback for `self_host.bonjour_model` so `this Mac` always classifies accurately (`laptop` / `desktop`).
