# Design: Helper Timeout Cleanup & Localized Camera Prompt (Wave 8)

## Key Decisions

1. **Process-group graceful timeout (`_run_helper_subprocess`)**:
   - In production (`subprocess.run is _ORIG_SUBPROCESS_RUN`), `_run_helper_subprocess()` launches the helper with `start_new_session=True`. On `TimeoutExpired`, it signals the entire process group with `SIGTERM`, waits 1.5 s for graceful cleanup, and escalates to `SIGKILL` if still alive. When unit tests monkeypatch `subprocess.run`, it delegates directly so existing boundary mocks keep working.
2. **Swift `SIGTERM` cleanup & stale temp sweep**:
   - Because `runScanViaLaunchOuter`, `runConnectionViaLaunchOuter`, and `runAssociateOuter` block on `task.waitUntilExit()`, trapping `SIGTERM` via `DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global(qos: .userInitiated))` executes immediately, terminates `/usr/bin/open`, unlinks `outPath` (and `pwFile` for `associate`), and exits 143.
   - `sweepStaleHelperTempFiles()` removes orphaned `diting-{scan,conn,assoc}-*` files older than 300 s from `NSTemporaryDirectory()` so even prior `SIGKILL` leftovers are self-cleaned.
3. **Complete `.lproj` coverage + `DITING_LANG` forwarding**:
   - Both `en.lproj` and `zh-Hans.lproj` `InfoPlist.strings` include `NSCameraUsageDescription`, matching `helper/Info.plist`. `_helper.associate()` sets `DITING_LANG=i18n.get_lang()` in its child environment so `WiFiAssociate.swift`'s outer wrapper propagates the active `--lang` across LaunchServices.
