# Proposal: Menu Bar Instant Sync, Inline Checkup, Remote Camera Deadlock Fix & Layered Test Harness

## Why

Live desktop and paired-mobile testing of `diting v3.1.0` + `diting-mobile v0.7.1` exposed four coupled UX, reliability, and engineering gaps:

1. **Paired `diting daemon` deadlocks `_status_publisher()` & `command_poll_loop` at `T + 0.2s` (freezing Menu Bar on `"not associated"` AND breaking Mobile Remote Camera)**:
   - `RelayClient` stored `self._channel` privately without a `.channel` property, so `CaptureEngine._setup()` initialized `self._companion_channel = None`.
   - `0.2s` later, `daemon.py:_status_publisher()` ran `await engine.reconcile_companion()`, saw `desired_channel != None`, cancelled `_command_poll_task`, and awaited `ws_task` → `await writer.wait_closed()` (unbounded Python 3.11 TLS `StreamWriter.wait_closed()`, which hangs indefinitely on half-closed TLS sockets).
   - That deadlock froze `~/.diting/daemon-status.json` permanently on its pre-`_setup()` `"link_state": "disassociated"` snapshot AND left `diting daemon` with **zero** active `CameraSessionDriver` / `command_poll_loop`, making mobile remote camera completely unreachable!
   - Furthermore, `CamStream.frames()` leaked a noisy `ValueError: I/O operation on closed file` traceback whenever `CamStream.close()` closed `stdout` on session stop.
2. **Menu Bar feels sluggish and lacks in-process Wi-Fi reactivity**:
   - `MenuBarController.swift` polled `daemon-status.json` solely on a `5.0s` timer with no `kqueue` directory watcher and no in-process `CoreWLAN` / `SCDynamicStore` fallback, so even transient daemon startup gaps or stopped-daemon states left the popover blank or falsely reporting `(not associated)`.
3. **Menu Bar Checkup shells out to `Terminal.app` & footer button `"Auto-start"` truncates to `"Auto-st…"`**:
   - Clicking `Checkup` closed the popover and opened a Terminal window instead of running the privacy & router audit inline inside the Menu Bar popover.
   - Placing three pill buttons (`TUI` + `Checkup` + `Auto-start`), a version string, and two icon buttons in a single `392 pt` footer row exceeded the `360 pt` horizontal budget by ~24 pt, causing SwiftUI to truncate `"Auto-start"` into an ambiguous `"Auto-st…"`.
4. **No native Swift `XCTest` Menu Bar test harness or repo-wide `gtmux`-grade layered test verification**:
   - `helper/Package.swift` compiled everything into a single `.executableTarget`, preventing `@testable import` unit, AppKit `NSHostingView` layout/truncation/pixel-diff, and mock-CLI controller tests (`swift test`), and CI only ran `swift build` without executing any Swift tests or validating layered (`L1`–`L4` / `G` / `M`) test architecture coverage.

## What Changes

- **Daemon & Companion Non-Blocking Lifecycle (`src/diting/companion/`, `src/diting/capture.py`, `src/diting/daemon.py`, `src/diting/_helper.py`)**:
  - Expose `.channel` property on `RelayClient` and `CompanionSink` so `CaptureEngine._companion_channel` always matches the active pairing at `_setup()`.
  - Bound `ws_client.run_ws_session` `writer.wait_closed()` (`timeout=1.5s`) and every task cancellation await across `CaptureEngine.reconcile_companion`, `CaptureEngine._teardown`, and `runtime.command_poll_loop` (`timeout=2.0s`) so a slow TLS socket or worker thread can never deadlock `_status_publisher()` or command polling.
  - Prepare `CaptureEngine` (`engine.prepare()`) *before* writing the initial `daemon-status.json` snapshot, emit reactive debounced status updates (`<= 0.5s`) on Wi-Fi association and latency transitions, and handle closed-pipe `ValueError` / `OSError` cleanly in `CamStream.frames()`.
- **Instant Menu Bar Reactivity, Inline Checkup & Zero-Truncation Layout (`helper/Sources/diting-tianer/`)**:
  - Add directory-level `DispatchSourceFileSystemObject` (`kqueue`) watchers on `<stateDir>` and `<configDir>`, `CWEventDelegate` Wi-Fi interface notifications, `1.5s` active-popover refresh cadence, and in-process `CoreWLAN` + `SCDynamicStore` live association fallback so Wi-Fi SSID / RSSI / association state reflects in `< 50 ms` whether `daemon` is running, starting, or stopped.
  - Implement an **Inline Room Privacy & Router Checkup Drawer** inside `MenuBarPopoverView` backed by background `diting checkup --duration 8s --json` execution (rendering verdict, LAN camera findings, Wi-Fi spy-cam APs, separated BLE trackers, and Router UPnP/NAT-PMP/DNS audit rows inline with Re-run and Copy actions — zero `Terminal.app` popup).
  - Widen the popover to `408 pt`, relocate **Launch at Login (`开机自启`)** into the Daemon control strip with clear labeling, enforce `.fixedSize(horizontal: true, vertical: false)` on pill controls so labels never clip into `"Auto-st…"`, and support injectable CLI / radio seams for deterministic testing.
- **Native Swift `XCTest` Menu Bar Suite & `gtmux`-Inspired Layered Test Architecture (`helper/Package.swift`, `helper/Tests/DitingMenuBarTests/`, `scripts/check_test_architecture.py`, `tests/TESTING.md`, `docs/zh/TESTING.md`)**:
  - Split `helper/Package.swift` into `DitingAppCore` (`.target`), `diting-app` (`.executableTarget` preserving embedded `__TEXT,__info_plist`), and `DitingMenuBarTests` (`.testTarget`).
  - Ship comprehensive `DitingMenuBarTests` covering L1 models/parsers/fallback, L2 `NSHostingView` EN+ZH zero-truncation (`NSTextField` intrinsic fit) + pixel-diff observability across all popover states, and L3 `kqueue` directory watcher + mock-CLI inline Checkup/Pairing/Camera/Daemon controller flows.
  - Add `scripts/check_test_architecture.py` (enforced by `./scripts/check-design.sh` and `make check`) verifying layered (`L1`, `L2`, `L3`, `L4`, `G`, `M`) test catalogue completeness across Python `tests/`, Swift `helper/Tests/`, and JS `relay/test/`, and run `swift test` in `Makefile`, `.githooks/pre-push`, and `.github/workflows/test.yml`.

## Surfaces

- **CLI**: No flag breaking changes; `diting daemon` and `diting companion` benefit from non-blocking WS teardown and clean `CamStream` shutdown.
- **TUI**: Benefits from bounded `ws_client` / `command_poll_loop` teardown and clean `CamStream` stop handling when running standalone without daemon.
- **Daemon**: Fixes critical paired-boot `_status_publisher` + `command_poll_loop` deadlock, eliminates startup `"disassociated"` flash, and publishes reactive sub-second status updates on link transitions.
- **Menu Bar**: Adds `< 50 ms` `kqueue` + `CWEventDelegate` + in-process `CoreWLAN`/`SCDynamicStore` live Wi-Fi state, inline Room & Router Checkup drawer (no Terminal popup), relocated & untruncated Launch-at-Login control, and native `swift test` (`DitingMenuBarTests`) harness.
- **Relay**: Not applicable — existing `/v1/channel/:id/{ws,command,media}` Worker/DO routes already operate as designed.
- **Mobile**: Paired fix in `../diting-mobile` adds hybrid WSS + HTTP `/media` fallback polling, stream-restart `seq == 1` recovery, Menu-Bar-first context-aware camera troubleshooting copy (EN + ZH), and full mobile copy/UX audit fixes.

## Impact

- Affected specs: `macos-helper`, `companion-bridge`, `headless-capture`.
- Affected code: `src/diting/companion/{relay_client,sink,ws_client,runtime}.py`, `src/diting/{capture,daemon,_helper}.py`, `helper/Package.swift`, `helper/Sources/**`, `helper/Tests/DitingMenuBarTests/**`, `scripts/{check-design.sh,check_test_architecture.py}`, `Makefile`, `.githooks/pre-push`, `.github/workflows/test.yml`, `tests/TESTING.md`, `docs/zh/TESTING.md`.
