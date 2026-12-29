# Tasks: Helper Timeout Cleanup & Localized Camera Prompt (Wave 8)

- [x] Add `NSCameraUsageDescription` to `helper/Resources/en.lproj/InfoPlist.strings` and `helper/Resources/zh-Hans.lproj/InfoPlist.strings`.
- [x] Add `_run_helper_subprocess()` with process-group `SIGTERM` → grace → `SIGKILL` timeout teardown in `src/diting/_helper.py`, wire it into `scan_with_error()`, `connection_identity()`, and `associate()`, and forward `DITING_LANG=i18n.get_lang()` in `associate()`.
- [x] Trap `SIGTERM` to terminate `/usr/bin/open` and unlink temp files + sweep stale temp files (> 5 min) in `helper/Sources/diting-tianer/WiFiScan.swift` and `WiFiAssociate.swift`, and verify Swift build passes with zero warnings/errors.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add regression tests in `tests/test_helper_timeout_wave8.py`, and run mutation sanity check + `make check`.
