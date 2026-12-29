# Proposal: Helper Timeout Cleanup & Localized Camera Prompt (Wave 8)

## Why

1. **Orphaned helper processes & temp files on timeout**: `src/diting/_helper.py` runs `scan`, `connection`, and `associate` with `subprocess.run(..., timeout=...)`, which sends `SIGKILL` directly to the outer helper process without letting it terminate `/usr/bin/open` or clean up its handoff temp files (`diting-scan-*`, `diting-conn-*`, `diting-assoc-*`). Over long-running sessions this leaks temp files (and, for `associate`, potentially a staged password file) and can leave `/usr/bin/open` orphaned.
2. **Missing localized `NSCameraUsageDescription` & `DITING_LANG` forwarding on `associate`**: `helper/Resources/en.lproj/InfoPlist.strings` and `zh-Hans.lproj/InfoPlist.strings` omit `NSCameraUsageDescription` (macOS does not fall back to `Info.plist` when an `.lproj` strings file exists), and `_helper.associate()` does not inject `DITING_LANG=i18n.get_lang()` into the subprocess environment when the user ran `diting --lang zh`.

## What Changes

- **Python helper runner (`src/diting/_helper.py`)**: Add `_run_helper_subprocess()` using `Popen(..., start_new_session=True)` with `SIGTERM` → grace → `SIGKILL` process-group teardown on timeout for `scan_with_error()`, `connection_identity()`, and `associate()`, while delegating cleanly when `subprocess.run` is monkeypatched in tests. Inject `DITING_LANG=i18n.get_lang()` in `associate()`.
- **Swift helper outer wrappers (`helper/Sources/diting-tianer/WiFiScan.swift`, `WiFiAssociate.swift`)**: Add `runLaunchTaskWithSignalCleanup()` (trapping `SIGTERM` via `DispatchSource.makeSignalSource` to terminate `/usr/bin/open` and remove temp files) and `sweepStaleHelperTempFiles()` (sweeping orphaned `diting-{scan,conn,assoc}-*` files older than 5 min on startup).
- **Localized helper InfoPlist strings (`helper/Resources/{en,zh-Hans}.lproj/InfoPlist.strings`)**: Add `NSCameraUsageDescription` with EN/ZH parity.

## Impact

- Affected spec: `macos-helper`.
- Rebuilds `helper/diting-tianer.app` locally to verify zero Swift compiler warnings/errors.
