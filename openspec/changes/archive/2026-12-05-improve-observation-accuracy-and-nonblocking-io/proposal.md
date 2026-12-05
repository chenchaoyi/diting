# Proposal: Fix observation accuracy bugs and eliminate 1 Hz blocking subprocess forks

## Why

Source-level review across acquisition (`main.swift`, `macos_backend.py`, `_dynamic_store.py`, `lan.py`, `latency.py`), real-time engines (`environment.py`, `threats.py`, `insights.py`), and offline analysis (`analyze.py`, `cli.py`) uncovered concrete accuracy and responsiveness defects (`W-P1-2`, `W-P1-3`):

1. **Swift helper & acquisition bugs**: `runScanViaLaunchOuter` / `runNotifyViaLaunchOuter` omit `open -n` (allowing concurrent launches to collide); `runBLEScan` / `runCamStreamAndExit` do not pin ARC roots before `dispatchMain()`; `sampleSecurity` checks weakest-first (reporting WPA2 on WPA2/WPA3 transitional APs); Eddystone-EID uses `0x40` instead of spec `0x30`; `macos_backend.py` overwrites CoreWLAN `"6 GHz"` band with `_band_from_channel_number`; `apple_continuity.py` swaps high/low nibble labels relative to `ble.py` & `main.swift`.
2. **1 Hz event-loop blocking**: `macos_backend.py` forks `/usr/sbin/ipconfig` and `/usr/sbin/netstat` synchronously at 1 Hz (~172,800 forks/day), `_dynamic_store.py` recreates `SCDynamicStore` per tick, and `DitingApp.action_reroam` calls blocking `force_reroam()` (`sleep(0.3)`) on the UI thread.
3. **LAN & WAN accuracy bugs**: `LANInventoryPoller._merge_arp_into_state` drops `nbns_name` / `upnp_*` on every periodic ARP sweep; `lan_classify.py` classifies all `Microsoft Corporation` hosts (including Surface PCs) as `gaming`; `latency.py` picks IPv6 DNS servers for IPv4-only `/sbin/ping` causing 100% WAN packet loss on IPv6-first networks.
4. **Engine & analyzer accuracy bugs**: `EnvironmentMonitor` uses a fixed 5s spike window that starves ~7s-scanned neighbor APs and reports total history age instead of excursion duration; `ThreatEngine` misses `security_downgrade` on `roam` and bumps `follows_you` epochs on VPN-only router jitter; `InsightEngine` counts `at_launch` arrivals toward `new_device_cluster`; `cli.py` sorts multi-file events lexicographically instead of by parsed epoch; `analyze.py` ignores `roam` in `aggregate_per_network` (with an $O(N\times M)$ scan), collapses multi-day hours in `aggregate_ble_population`, and includes heartbeat events (`link_sample`/`scan_summary`/`session_meta`) in T4 off-hours ratios.

## What Changes

- Fix all Swift helper (`main.swift`), `apple_continuity.py`, `_dynamic_store.py`, `macos_backend.py`, `tui.py`, `lan.py`, `lan_classify.py`, `latency.py`, `environment.py`, `threats.py`, `insights.py`, `analyze.py`, and `cli.py` issues listed above.
- Update `tests/TESTING.md`, `docs/zh/TESTING.md`, and add unit/regression tests for every fix.

## Impact

- Zero wire-protocol or CLI breaking changes; dramatically lower CPU/fork overhead and measurably more accurate Wi-Fi/BLE/LAN/WAN/RF/threat/analysis outputs.
