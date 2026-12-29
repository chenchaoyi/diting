## ADDED Requirements

### Requirement: Swift helper SHALL harden camera capture, signal-safe disclaim, build atomicity, and CLI argument validation
`CameraCommands.swift` SHALL select the highest supported `AVCaptureSession.Preset` via `canSetSessionPreset` after adding the video input, observe session runtime errors and camera disconnects plus a first-frame stall watchdog in `camstream`, support single-axis `--width`/`--height` downscaling, and use monotonic `ProcessInfo.processInfo.systemUptime` for warmup and throttling. `Disclaim.swift` SHALL mask `SIGTERM`/`SIGINT`/`SIGHUP` across `posix_spawn` (restoring an empty mask in the child), resolve the executable path via `Bundle.main.executablePath`, exit non-zero on `waitpid` failure, and honor non-empty regional `DITING_LANG` prefixes (`zh-Hans`). `BLEScan.swift` SHALL cancel `connectedTimer` on `.resetting` and restart; `StatusAndNotify.swift` SHALL validate `DITING_LOC_SETTLE` is finite and non-negative; `AppDelegate.swift` SHALL stop location updates after settling, handle globally disabled Location Services, map `.poweredOff` to `.denied`, and refit window height; `main.swift` SHALL exit 64 on unknown `--flags` rather than launching the GUI; and `helper/build.sh` SHALL force relink when `Info.plist` is newer than the binary and assemble/sign in a staging directory before atomically replacing `diting-tianer.app`.

#### Scenario: Unknown CLI flags exit 64 instead of launching the GUI
- **WHEN** `diting-tianer --unknown-flag` is invoked
- **THEN** the helper writes an error to stderr and exits 64 without starting `NSApplication.shared.run()`

#### Scenario: Info.plist edit forces Swift relink and atomic bundle swap
- **WHEN** `helper/build.sh` runs after `Info.plist` is modified
- **THEN** the stale release binary is removed prior to `swift build` and the bundle is assembled and signed in a staging path before replacing `diting-tianer.app`
