## ADDED Requirements

### Requirement: Helper invocations SHALL clean up process groups and temporary files on timeout and localize camera prompts
Python helper invocations (`scan_with_error()`, `connection_identity()`, and `associate()`) SHALL run in a dedicated POSIX process group (`start_new_session=True`) and, on timeout, send `SIGTERM` followed by a bounded grace window before escalating to `SIGKILL`. `associate()` SHALL propagate `DITING_LANG` matching the active `i18n` locale. The Swift helper's LaunchServices outer wrappers (`WiFiScan.swift`, `WiFiAssociate.swift`) SHALL trap `SIGTERM` to terminate `/usr/bin/open` and unlink staged temporary files (`diting-scan-*`, `diting-conn-*`, `diting-assoc-*`), and SHALL opportunistically sweep stale temporary files older than 5 minutes. Both `helper/Resources/en.lproj/InfoPlist.strings` and `helper/Resources/zh-Hans.lproj/InfoPlist.strings` SHALL define `NSCameraUsageDescription`.

#### Scenario: Helper timeout sends SIGTERM before SIGKILL and cleans up
- **WHEN** a helper `scan`, `connection`, or `associate` subprocess exceeds its timeout
- **THEN** `_run_helper_subprocess()` delivers `SIGTERM` to the process group before escalating to `SIGKILL`
- **AND** the Swift outer wrapper removes its temp handoff files on `SIGTERM`

#### Scenario: Helper localization covers NSCameraUsageDescription and associate locale
- **WHEN** `diting` runs with `--lang zh` and invokes `_helper.associate()`
- **THEN** `DITING_LANG=zh` is forwarded in the subprocess environment
- **AND** both `en.lproj/InfoPlist.strings` and `zh-Hans.lproj/InfoPlist.strings` define `NSCameraUsageDescription`
