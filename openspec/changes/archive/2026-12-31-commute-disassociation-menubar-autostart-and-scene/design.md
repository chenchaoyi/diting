# Design

## 1. Unassociated AWDL Radio Detection & Commute Outage Fencing

- **CoreWLAN idle AWDL discriminator**: On Apple Silicon macOS, `CWInterface.wlanChannel()` remains non-`None` while Wi-Fi is unassociated (tuned to an AWDL/scan channel). Both `MacOSWiFiBackend.get_connection()` / `permission_state()` and Swift `WiFiScan.swift` (`isInterfaceAssociated`) check `powerOn() is False` first, and treat `wlanChannel != None` as unassociated when `ssid`, `bssid`, `rssiValue` (`0`/`None`), `activePHYMode` (`0` / `.modeNone`), `transmitRate` (`0`/`None`), `ip_address`, and `router_ip` are all absent. TCC-redacted associated links retain negative `rssiValue`, non-zero `activePHYMode`, or active IPv4/router state and continue reporting associated.
- **Immediate poller stop & network-change fence**: `CaptureEngine._latency_consumer` and `DitingApp._consume_latency` break out of `LatencyPoller` whenever `live is None or not live.router_ip or live.router_ip != current_gw`. `OutageTracker.observe_network_change()` discards in-flight `_consec_losses` and open `_active["router"|"wan"]` streaks tied to a prior network, while `observe_sample()` tracks `last_loss_ts`/`last_loss_mono` (clamping >15 s unprobed gaps) and `had_overlapping_wan_outage` (preserving genuine co-started WAN+router outages when WAN recovers first).
- **Historical commute artifact healing**: `weekly_report._filter_isolated_router_copp_blips()` filters isolated `router` `loss_burst` records (`< 30 s` CoPP blips or `> 300 s` unassociated/stealth spans) that have zero overlap with any `wan` or `wifi` outage, preserving real 30–300 s home-router crashes on `dns_eq_gateway` networks while healing multi-minute commute artifacts.

## 2. Companion Menu Bar LaunchAgent (`dev.ccy.diting.menubar`)

- `daemon.py` defines `MENUBAR_LABEL = "dev.ccy.diting.menubar"` (`~/Library/LaunchAgents/dev.ccy.diting.menubar.plist`) resolving `<diting.app>/Contents/MacOS/diting-app --menubar` with `RunAtLoad: True`, `KeepAlive: False`, `ProcessType: "Interactive"`, and `LimitLoadToSessionType: "Aqua"`.
- `install_launch_agent()` writes both plists, bootstraps `dev.ccy.diting.daemon`, and launches `diting.app` via `/usr/bin/open -g` only if `menubar.lock` is not already held (preventing duplicate launches when toggled inside Menu Bar).
- `uninstall_launch_agent()` boots out `dev.ccy.diting.daemon` and unlinks both plist files without calling `launchctl bootout` on `dev.ccy.diting.menubar` unless `stop_menubar=True` is requested (so clicking `Auto-start: Off` inside the Menu Bar never terminates the live UI).
- `install.sh` and `update.py` invoke `diting daemon install` during upgrades whenever `dev.ccy.diting.daemon.plist` is present, migrating existing `v3.2.1` auto-start installs automatically. `scripts/render_homebrew_cask.py` adds `dev.ccy.diting.menubar` to `uninstall launchctl:` and `zap trash:`.

## 3. Dynamic Unpinned Scene Re-Evaluation

- `CaptureEngine` tracks whether `scene_source` is unpinned (`not in ("cli", "env")`) and exposes a callback/method re-evaluating `resolve_scene_from_yaml` -> `classify_environment` upon `(ssid, security, router_ip)` changes and on the first non-empty `ScanUpdate` of a new SSID (with BSSID-density hysteresis `>= 30` to enter `office` and `< 20` to return to `home` when security is non-Enterprise on the same SSID).
- When `scene` transitions, `_scene_mod.set_scene(new_scene)` updates global state, unpinned `BLEPoller`/`LANPoller` thresholds update in place, and `daemon.py` updates `daemon.lock`, `daemon-status.json`, and `desktop_status`. `DitingApp` applies the same unpinned scene refresh and clears `_lan_hosts`, `_lan_poller` cached hosts, and `_gateway_audit_findings` on subnet switches.

## 4. Familiarity Hygiene, Log Rotation & Non-Blocking Companion Control

- `familiarity.py` expands `_ROTATING_MFG_VENDORS` + raw little-endian CID extraction + sparse-zero rejection (`body >= 6` bytes with `<= 1` non-zero byte), purges legacy unpinned non-identifying `ble:<hex>` records in `_prune()`, enforces `_MAX_BLE_ENTITIES = 1200` + 3-day TTL on 1-day/<=2-sighting transient BLE records, tracks `_dirty` to skip no-op `flush()` disk writes, opens `.lock` with `0o600`, and stores optional LAN `label`/`device_class`/`last_ip`/`scenes_seen`/`last_ssid`.
- `daemon.py` switches `_rotate_log_if_needed` to in-place `0o600` copy-truncate and runs it periodically inside `_status_publisher` so `launchd`'s open `fd 1`/`fd 2` inode never detaches; Python entrypoints and Swift `MenuBarController.runDitingCapture` scrub `MallocStackLogging*` environment variables.
- `companion/runtime.py` dispatches slow control commands (`checkup.run`, `lan.port_scan`, `lan.wol`) onto a bounded 2-worker `ThreadPoolExecutor` with per-command single-flight guards so `camera.stop` and `camera.keepalive` stay sub-millisecond responsive.
