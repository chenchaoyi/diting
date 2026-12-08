# Proposal: Live Morning Self-Test Fixes & Polish (`v2.2.5`)

## Why

A full live morning self-test on `diting 2.2.4` in a dense corporate Wi-Fi/BLE environment (119 Wi-Fi APs, 80+ active BLE devices, `/17` Wi-Fi + VPN) surfaced 9 concrete, user-visible bugs and polish gaps:

1. **Fragmented `session start` census folds**: `_fold_at_launch_census()` only collapses contiguous runs of `at_launch` BLE events; because presence-gated `at_launch` events carry backdated `first_seen` timestamps that interleave with non-`at_launch` events, `EventsScreen` displays 3–4 separate `session start` rows.
2. **Out-of-order timestamps in bottom `EventsPanel`**: Backdated `BLEDeviceSeenEvent` arrivals render out of chronological order (`10:01:11` followed by `10:01:06`) in the live bottom strip.
3. **`_looks_like_rotating_id()` false-positives & familiarity pollution**: `_ROTATING_ID_RE` matches any non-space string ≥16 chars, hiding real hardware names like `BOE_d49e3b416bd9` as `(rotating ID)`; meanwhile true rotating Base64 app tokens (`NGNSCTGi1VWQot0QpKQUXGV20`) still enter `familiarity_key()` as unique `"first_time"` devices.
4. **Missing reachable gateway on ARP-empty corporate/VPN LANs + `1 hosts` grammar**: When ICMP ping reaches `conn.router_ip` (e.g. `11.10.128.1` in 5 ms) while `arp -an` is empty, `LANInventoryPoller` drops the gateway entirely and diagnostics prints `1 hosts`.
5. **`diting companion status --json` rejected**: Only read-only subcommand lacking `--json` support.
6. **Residual English strings in ZH mode**: `analyze` prints `位置权限：granted`, `troubleshoot` leaves check names/source/summaries untranslated, and `BLEDetailScreen` leaves `type`/`device_class` (`AirPlay target`) untranslated even though the list view translates them.
7. **Raw JSON in `diting replay`**: `link_sample` and `scan_summary` lack human formatters, and rotating BLE token names print raw Base64.
8. **BLE vendor split, missing JSON fields & office device coverage**: `Apple Inc.` vs `Apple, Inc.` split Apple into two buckets; `_ble_device_to_dict()` omits `device_class` and `battery_pct`; `SIBYL` / `WUQI` and common named accessory classes (`Keyboard`, `Trackpad`, `Band`, `Printer`) are unmapped.
9. **Redundant `Apple` / `Apple, Inc.` double line in `LANDetailScreen`**: Trivial corporate-suffix-only `vendor_raw` repeats the same brand on a second line.

## What Changes

- **Events & TUI (`src/diting/tui/app.py`)**: Merge all `at_launch` BLE events into a single `session start` fold in `_fold_at_launch_census()`; maintain chronological order in `EventsPanel`; narrow `_looks_like_rotating_id()` so vendor-prefixed/MAC-suffixed names (`BOE_d49e3b416bd9`) stay readable; unify `"Apple Inc."` → `"Apple, Inc."` in `_BLE_VENDOR_DISPLAY`; translate `type`/`device_class` in `BLEDetailScreen`; fix `1 host` singular; deduplicate trivial corporate-suffix `vendor_raw` in `LANDetailScreen`.
- **BLE & Familiarity (`src/diting/ble.py`, `src/diting/familiarity.py`, `src/diting/cli/sensors_cmd.py`)**: Exclude ephemeral rotating tokens from `familiarity_key()` `ble:vn:` keys; add `SIBYL` and `Wuqi` name-vendor patterns and name-based `device_class` fallback; emit `device_class` and `battery_pct` in `_ble_device_to_dict()`.
- **LAN (`src/diting/lan.py`)**: Preserve an ICMP-reachable `conn.router_ip` as a gateway `LANHost` (`mac="—"`) when `arp -an` omits it, upgrading seamlessly when ARP learns its MAC.
- **CLI & i18n (`src/diting/cli/companion_cmd.py`, `src/diting/cli/replay_cmd.py`, `src/diting/cli/troubleshoot_cmd.py`, `src/diting/analysis/render.py`, `src/diting/i18n.py`)**: Support `diting companion status --json`; format `link_sample` / `scan_summary` and mask rotating tokens in `replay`; localize `analyze` permission status and `troubleshoot` human output while keeping JSON stable English.
- **Release (`pyproject.toml`, `uv.lock`)**: Bump version to `2.2.5`.

## Capabilities

### Modified Capabilities
- `tui-shell`: Single consolidated `session start` census fold, chronological `EventsPanel`, accurate rotating-ID detection, unified Apple display bucket, localized `BLEDetailScreen` type/class, `1 host` grammar, and deduplicated `LANDetailScreen` vendor continuation.
- `lan-inventory`: Reachable-gateway fallback when ICMP ping succeeds without an ARP table entry.
- `bluetooth-scanning`: Ephemeral token exclusion from familiarity keys, `device_class`/`battery_pct` in `scan --ble --json`, and expanded vendor/class heuristics.
- `cli`: `companion status --json`, readable `replay` formatting for `link_sample`/`scan_summary`, and ZH localization in `troubleshoot` and `analyze`.

## Impact

- Pure Python changes; `helper/Sources/`, `relay/`, and `companion-protocol` are untouched.
- Fully covered by deterministic offline tests under `make check`.
