# Design: Menu Bar Instant Sync, Inline Checkup, Camera Reliability & Layered Test Harness

## 1. Breaking the Paired-Daemon Deadlock & Eliminating Startup `"disassociated"` Flash

### Root-Cause Mechanics
1. `RelayClient.__init__` saved `self._channel = channel` without a public `@property def channel(self) -> str`. `CaptureEngine._setup()` evaluated `getattr(sink.client, "channel", None) -> None`, while `reconcile_companion()` loaded `desired_channel = st.channel` (`"ebYm..."`).
2. `0.2s` into `run_daemon_async()`, `_status_publisher()` saw `desired_channel != cur_channel`, cancelled `_command_poll_task`, and awaited `await task` without a timeout. Inside `command_poll_loop` → `ws_wake_loop` → `run_ws_session`, `finally: await writer.wait_closed()` had no timeout and stalled indefinitely on Python 3.11's TLS `SSLProtocol` close handshake, wedging `_status_publisher()` before its first post-setup `write_daemon_status()` call and leaving `_command_poll_task` permanently dead.

### Structural Fixes & Class-Wide Guards
- Add `@property def channel(self) -> str` on both `RelayClient` and `CompanionSink`.
- Wrap `await writer.wait_closed()` in `asyncio.wait_for(..., timeout=1.5)` inside `ws_client.py` (and audit every `StreamWriter.wait_closed()` across `src/diting/`).
- Wrap every `task.cancel(); await task` in `CaptureEngine.reconcile_companion()`, `CaptureEngine._teardown()`, and `runtime.command_poll_loop()` in `asyncio.wait_for(..., timeout=2.0)` so teardown is strictly bounded.
- Extract idempotent `engine.prepare()` from `engine.run()` so `run_daemon_async()` initializes `startup_conn` and `_companion_sink` *before* writing the first `daemon-status.json`, and trigger an immediate debounced status write whenever `_wifi_consumer` receives a `ConnectionUpdate` or `_latency_consumer` records its first RTT sample.
- In `_helper.CamStream.frames()`, catch `(ValueError, OSError)` when `self._closed` is `True` so closing `stdout` from `CamStream.close()` exits the iterator cleanly without logging a false error traceback.

## 2. Menu Bar Instant Reactivity (`kqueue` + `CWEventDelegate` + In-Process Radio Fallback)

- **Why directory `kqueue` instead of file `kqueue`**: `daemon.py` writes `daemon-status.json` atomically via temp-file + `os.replace()`. Watching a file descriptor directly loses updates after the first inode swap unless constantly re-armed; watching the parent directories (`~/.diting` and `~/.config/diting`) with `DispatchSource.makeFileSystemObjectSource(..., eventMask: [.write, .rename, .delete])` + a `60 ms` coalesce debounce delivers every atomic status/lock/pairing update in `< 80 ms` with zero polling overhead when idle.
- **In-process `CoreWLAN` + `SCDynamicStore` live radio merge**:
  - `diting.app` already links `CoreWLAN`, `CoreLocation`, and `SystemConfiguration` and holds the user's Location TCC grant.
  - `readLiveRadioFallback()` queries `CWWiFiClient.shared().interface()` (`wlanChannel() != nil`, `rssiValue()`, `ssid()`) and falls back to `SCDynamicStore` (`State:/Network/Interface/<iface>/AirPort` → `CachedScanRecord` `SSID_STR`) in `< 0.5 ms`.
  - Merging rule in `readLiveMenuSnapshot(radioProvider:)`:
    - When `daemon` is stopped: still populate live `linkState` / `ssid` / `rssiDbm` from `radioProvider` so the user always sees their Mac's real Wi-Fi connection in Zone 2 alongside a concise inline daemon-paused banner + `Start Daemon` button!
    - When `daemon` is running: if `daemon-status.json` is fresh (`updated_at` within `15s`) and reports `link_state == "associated"`, merge daemon's `gatewayRttMs`/`wanRttMs`/`lanCount`/`bleCount` while preferring live `radioProvider` `ssid`/`rssiDbm` whenever daemon's `ssid` is `nil` or `daemon-status.json` is still warming up / stale (`> 15s`)!
  - Register `CWEventDelegate` (`ssidDidChangeForWiFiInterface`, `bssidDidChangeForWiFiInterface`, `linkDidChangeForWiFiInterface`, `powerStateDidChangeForWiFiInterface`) so Wi-Fi transitions repaint the status icon and popover immediately, plus a `1.5s` timer while `popover.isShown` (`15s` background safety timer when closed).

## 3. Inline Menu Bar Checkup & Zero-Truncation Layout

- **Layout redesign (`408 pt` width)**:
  - Move **Auto-start (`开机自启`)** out of the bottom tool footer into Zone 1 / Zone 2 Daemon control strip as an unambiguous toggle pill (`Auto-start On` / `Auto-start Off`, `开机自启：开` / `开机自启：关`), freeing ~105 pt in the footer.
  - Apply `.fixedSize(horizontal: true, vertical: false)` to `PopoverPillButton` so SwiftUI never silently truncates any button title into `"Auto-st…"`.
  - Footer cleanly holds `[> Open TUI]` + `[🛡 Checkup]` on the left, and `vX.Y.Z` + `[🔒 Permissions]` + `[⏻ Quit]` on the right (~265 pt total inside `376 pt` inner width — >110 pt breathing room in both EN and ZH!).
- **Inline Checkup Drawer**:
  - Clicking `Checkup` (`隐私体检`) toggles/expands Zone 4.5 (`checkupSection`) inside the popover (never closing the popover or launching `Terminal.app`) and runs `diting checkup --duration 8s --json` on `bgQueue`.
  - While `checkupBusy` is true, `popover.behavior` switches to `.semitransient` (restored to `.transient` once idle) and results persist on `MenuBarViewModel` so reopening the popover always retains the latest scan report.
  - Parses `verdict`, `lan_hosts_scanned`, `wifi_aps_scanned`, `ble_devices_scanned`, `lan_findings`, `wifi_findings`, `ble_findings`, `gateway_audit` (`verdict`, `gateway_ip`, `risky_open_ports`, `upnp_mappings`, `nat_pmp_external_ip`, `dns_nxdomain_hijacked`), and `errors` into `CheckupReportSnapshot`, rendering four structured rows (`LAN Cameras`, `Wi-Fi Spy-APs`, `BLE Trackers`, `Router & DNS`) plus `Re-run` and `Copy` buttons.

## 4. `gtmux`-Inspired Menu Bar `XCTest` & Repo-Wide Layered Test Architecture

- **SwiftPM Target Split (`helper/Package.swift`)**:
  - `DitingAppCore` (`.target` at `Sources/diting-tianer`, replacing top-level `main.swift` with `AppEntry.swift` exposing `runDitingAppMain()`).
  - `diting-app` (`.executableTarget` at `Sources/DitingAppLauncher` calling `runDitingAppMain()`, preserving `-Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker Info.plist`).
  - `DitingMenuBarTests` (`.testTarget` at `Tests/DitingMenuBarTests` importing `@testable import DitingAppCore`).
- **Three Menu Bar Automated Test Pillars (`cd helper && swift test`)**:
  1. `MenuBarModelAndSnapshotTests.swift` (L1): `CheckupReportSnapshot.parse`, `WeeklySummarySnapshot.parse`, `buildDitingPairingURI`, status-bar Retina icon & dot-state rules, and `readLiveMenuSnapshot` merging with injected `LiveRadioSnapshot` (proving live Wi-Fi appears even when `daemon-status.json` is stale/disassociated or daemon is stopped).
  2. `MenuBarLayoutAndTruncationTests.swift` (L2, modeled on `gtmux` `DeliveryCardLayoutTests` & `NotificationPreferencesLayoutTests`): hosts `MenuBarPopoverView` inside a real AppKit `NSHostingView` + offscreen `NSWindow` across EN and ZH and all 10 UI states; walks every rendered `NSTextField` to assert **zero unintended `…` truncation** and `intrinsicContentSize.width <= bounds.width + 1.0`, asserts fixed width (`408 pt`) with downward height growth when Pairing or Checkup drawers open, and proves pixel-level observability (`XCTAssertNotEqual` on PNG renders when SSID, RSSI, weekly score, QR, or Checkup findings change).
  3. `MenuBarControllerIntegrationTests.swift` (L3): exercises `DirectoryFileWatcher` (`kqueue` coalesced callback on atomic `os.replace`-style rewrites) and mock-CLI `MenuBarActionRunner` flows (inline Checkup JSON execution without Terminal, Pair/Unpair, Camera toggle, Daemon start/stop/auto-start).
- **Repo-Wide Test Architecture Gate (`scripts/check_test_architecture.py`)**:
  - Classifies and audits every test file across Python (`tests/test_*.py`), Swift (`helper/Tests/**/*.swift`), and Cloudflare Worker JS (`relay/test/*.test.js`) against `diting`'s six verification layers (`L1` Unit/Pure Logic, `L2` Component/Contract, `L3` Runtime Integration, `L4` Application Journeys, `G` Quality Gates, `M` Manual/Hardware Boundaries), ensuring zero orphan/unclassified test files, non-empty test declarations, and synchronized `tests/TESTING.md` + `docs/zh/TESTING.md` architecture tables.
