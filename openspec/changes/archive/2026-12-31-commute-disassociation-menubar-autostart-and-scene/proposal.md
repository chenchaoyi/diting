# Proposal

## Why

Five hours of real-world commute, macOS reboot, and office-to-home operation on `v3.2.1` exposed five reliability and product-coherence gaps: (1) an unassociated Apple Silicon radio tuned to an AWDL/scan channel kept `LatencyPoller` pinging the stale office gateway for 45 minutes across a drive home and closed a phantom `2706.12s` router outage on home Wi-Fi attachment (`40/100 F`), (2) `Auto-start: On` only registered headless `dev.ccy.diting.daemon.plist` so `diting.app` Menu Bar never reappeared after macOS reboot, (3) `diting daemon` and `DitingApp` never re-evaluated auto-detected `scene` after commuting from enterprise office Wi-Fi to personal home Wi-Fi, (4) `diting-familiarity.json` accumulated `4,913` legacy/rotating raw BLE hex keys (`1.26 MB`, `new_ble_count: 1634`) and cross-scene office LAN peers kept the home Menu Bar status dot permanently orange, and (5) `daemon.err.log` (`0644`, unrotated at runtime) accumulated `5.03 MB` of inherited `MallocStackLogging` spam while slow remote checkup/port-scan commands shared the synchronous `camera.stop` dispatch thread.

## What Changes

- **Commute Disassociation & Outage Fence**: Detect CoreWLAN unassociated AWDL/scan idle radio state (`activePHYMode == 0`, `rssi == 0`, no SSID/BSSID/IPv4/router) across Python `MacOSWiFiBackend` and Swift `diting-app connection`; stop `LatencyPoller` immediately whenever `router_ip` becomes `None` or changes; fence `OutageTracker` across network transitions (`observe_network_change`), unprobed sample gaps (`last_loss_mono`), and co-started WAN/router outages (`had_overlapping_wan_outage`); and exclude isolated multi-minute `router`-only `loss_burst` artifacts (`> 300s` with zero overlapping `wan`/`wifi` outage) from 7-day health penalties.
- **Menu Bar Login LaunchAgent (`dev.ccy.diting.menubar`)**: Install and manage a companion Aqua LaunchAgent `~/Library/LaunchAgents/dev.ccy.diting.menubar.plist` (`RunAtLoad: true`, `KeepAlive: false`, `LimitLoadToSessionType: "Aqua"`, launching `diting.app/Contents/MacOS/diting-app --menubar`) alongside `dev.ccy.diting.daemon.plist` across `diting daemon install/uninstall`, Menu Bar `Auto-start`, `install.sh`, `diting update`, and Homebrew Cask `uninstall`/`zap`, without killing a live Menu Bar instance when toggling `Auto-start: Off` interactively.
- **Dynamic Scene Re-Evaluation Across Commutes**: Re-resolve unpinned (`scene_source not in ("cli", "env")`) scene classifications in `CaptureEngine`, `diting daemon`, and `DitingApp` when Wi-Fi `(ssid, security, router_ip)` changes or the first post-roam scan arrives, immediately updating `daemon-status.json`, `daemon.lock`, `desktop_status`, `BLEPoller`, and `LANPoller`.
- **Familiarity Hygiene, Scene-Scoped Unconfirmed LAN & Private-MAC Labels**: Expand rotating/telemetry BLE manufacturer CID exclusions (`0x00E0`, `0x011B`, `0x012D`, `0x027D`, `0x038F`, `0x079A`, `0x09C6`, `0xFFFF`) and sparse-zero payload filtering; self-heal legacy raw `ble:<hex>` bloat on load/prune with per-kind BLE quotas, dirty-gated `flush()`, and `0o600` lock files; enrich LAN familiarity records with hostname/device-class/scene metadata, format LAA private-MAC hosts readably, and scope `unconfirmed_lan_count` / Menu Bar warning dot to the active `home` network.
- **Daemon Log Privacy/Rotation, Async Control Offload & Sensor Resilience**: Enforce `0o600` and periodic in-place copy-truncate rotation on `daemon.{out,err}.log`, strip `MallocStackLogging*` environment variables across Python and Swift subprocesses, isolate per-event failures with supervisor restarts in `CaptureEngine` consumers, offload slow companion `checkup.run`/`lan.port_scan` onto a bounded worker pool so `camera.stop`/`camera.keepalive` never block, probe open gateway HTTP port `8080`, polish Menu Bar report debounce/checkup severity/terminal error notice, reset TUI LAN/gateway state on subnet roam, and prune 90-day orphaned `channels` rows in `relay/`.

## Surfaces

- **CLI**: `diting daemon install/uninstall/status`, `diting report`, `diting checkup`, and `diting update` honor companion Menu Bar LaunchAgent management, dynamic scene transitions, self-healing familiarity hygiene, and commute-safe 7-day outage scoring.
- **TUI**: `DitingApp` stops `LatencyPoller` on unrouted links, fences `OutageTracker` across network transitions, dynamically re-evaluates unpinned scene, and clears stale LAN hosts and gateway audit findings across subnet changes.
- **Daemon**: Dynamic scene re-evaluation on Wi-Fi transitions, `0o600` in-place copy-truncate runtime log rotation, `MallocStackLogging*` scrubbing, supervisor-protected sensor consumers, and non-blocking companion camera vs checkup/port-scan execution.
- **Menu Bar**: `dev.ccy.diting.menubar.plist` Aqua login auto-start, scene-scoped status-bar warning dot (`home` only), report copy busy guard, stale `launch-*.command` cleanup + missing-CLI inline error notice, and `"low"` checkup Markdown tier + multi-reason finding cards.
- **Relay**: `pruneExpired()` prunes 90-day orphaned `channels` rows with zero active child references; `wrangler.jsonc` enables Worker observability.
- **Mobile**: No breaking `companion-protocol` wire changes; `desktop_status.scene` and `weekly_summary` automatically reflect post-commute `home` truth and accurate 7-day health grades (`diting-mobile` companion UX fixes ship in paired mobile change).

## Non-goals

- Sending unconfigured WAN probes to public anycast IPs when `DNS == gateway` (explicitly prohibited by offline-first `link-health` privacy rules).
- Changing `companion-protocol` v4 JSON schemas or breaking existing CLI `--json` output keys.

## Capabilities

### New Capabilities

### Modified Capabilities
- `link-health`: Detect CoreWLAN unassociated AWDL idle radio, stop latency probes immediately when IPv4 routing disappears, fence `OutageTracker` across network changes and unprobed gaps, and exclude isolated multi-minute `router`-only `loss_burst` commute artifacts from weekly penalties.
- `macos-helper`: Manage companion `dev.ccy.diting.menubar` Aqua LaunchAgent for Menu Bar login auto-start, scope Menu Bar unconfirmed-LAN warning dot to `home`, debounce report export, and surface terminal-launch errors cleanly.
- `scenes`: Re-evaluate unpinned auto-detected or `scenes.yaml`-matched scene dynamically on Wi-Fi network transitions in `diting daemon`, `CaptureEngine`, and `DitingApp`.
- `familiarity-store`: Exclude rotating/telemetry BLE manufacturer payloads, self-heal legacy raw hex bloat with per-kind BLE quotas and dirty-gated flushes, persist LAN label/scene metadata, and scope weekly unconfirmed LAN reporting with readable Private-MAC labels.

## Impact

- `src/diting/`: `macos_backend.py`, `capture.py`, `outage_log.py`, `weekly_report.py`, `familiarity.py`, `daemon.py`, `update.py`, `camera_checkup.py`, `gateway_audit.py`, `i18n.py`, `cli/main.py`, `companion/runtime.py`, `tui/app.py`
- `scripts/`: `frozen_entry.py`, `render_homebrew_cask.py`
- `install.sh`
- `helper/Sources/diting-tianer/`: `WiFiScan.swift`, `MenuBarController.swift`, `MenuBarPopoverView.swift`
- `relay/`: `src/index.js`, `wrangler.jsonc`, `test/`
