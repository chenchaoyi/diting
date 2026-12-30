# Tasks: Menu Bar Instant Sync, Inline Checkup, Remote Camera Fix & Test Harness

## 1. Test Plan & Layered Test Architecture Design

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with the six-layer (`L1`–`L4`, `G`, `M`) × six-surface test architecture blueprint and the new regression cases for daemon companion deadlock, `CamStream` teardown, Menu Bar live radio sync, inline Checkup, zero-truncation layout, and `DitingMenuBarTests`
- [x] 1.2 Add `scripts/check_test_architecture.py` and wire it into `./scripts/check-design.sh` and `Makefile` (`make test-design`)

## 2. Daemon Status Deadlock & Remote Camera Pipeline Hardening

- [x] 2.1 Expose `.channel` on `RelayClient` and `CompanionSink`, bound `StreamWriter.wait_closed()` across `src/diting/` (`ws_client.py`), and bound task cancellation awaits in `CaptureEngine.reconcile_companion`, `CaptureEngine._teardown`, and `runtime.command_poll_loop`
- [x] 2.2 Add `CaptureEngine.prepare()` + reactive status callbacks in `daemon.py` so initial `daemon-status.json` carries live Wi-Fi state immediately without a false `"disassociated"` window, and handle closed-pipe teardown cleanly in `_helper.CamStream.frames()`
- [x] 2.3 Add targeted + class-wide Python regression tests (`tests/test_menubar_camera_and_daemon_sync.py`) covering paired daemon boot with slow/hung WS close, startup association status, and `CamStream.close()` during active iteration (verifying mutation sanity)

## 3. Menu Bar Instant Reactivity, Inline Checkup & Zero-Truncation Layout

- [x] 3.1 Split `helper/Package.swift` into `DitingAppCore` library, `diting-app` launcher executable (preserving embedded `__TEXT,__info_plist`), and `DitingMenuBarTests` test target; verify `helper/build.sh` builds & signs `helper/diting.app` identically
- [x] 3.2 Implement `LiveRadioProvider` (`CoreWLAN` + `SCDynamicStore` `CachedScanRecord` fallback + `CWEventDelegate`) and `DirectoryFileWatcher` (`kqueue` on `<stateDir>` and `<configDir>`) in `MenuBarController.swift` so live Wi-Fi and daemon/companion updates reflect in `< 100 ms`
- [x] 3.3 Implement `CheckupReportSnapshot` and the inline Room Privacy & Router Checkup drawer in `MenuBarPopoverView.swift` + `MenuBarController.swift` (`diting checkup --duration 8s --json`, Re-run, Copy, zero `Terminal.app` launch)
- [x] 3.4 Redesign `MenuBarPopoverView.swift` (`408 pt` width, relocate `Auto-start` to the Daemon strip with clear EN/ZH labeling, `.fixedSize(horizontal: true, vertical: false)` on pill buttons) to eliminate `"Auto-st…"` truncation

## 4. Native Swift `XCTest` Suite & CI Harness Integration

- [x] 4.1 Implement `helper/Tests/DitingMenuBarTests/MenuBarModelAndSnapshotTests.swift` (L1), `MenuBarLayoutAndTruncationTests.swift` (L2 `NSHostingView` EN+ZH zero-truncation + pixel-diff observability across 10 states), and `MenuBarControllerIntegrationTests.swift` (L3 `kqueue` watcher + mock-CLI inline Checkup/Pairing/Camera/Daemon flows)
- [x] 4.2 Wire `cd helper && swift test` into `Makefile` (`helper-test` & `check`), `.githooks/pre-push`, and `.github/workflows/test.yml` (`macos-tests`), update EN/ZH user & helper docs where Menu Bar Checkup / test commands are described, and run full `make check`
