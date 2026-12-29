## ADDED Requirements

### Requirement: `session_meta` and `analyze` SHALL surface Bluetooth permission status when BLE is monitored
When BLE monitoring is wired in `CaptureEngine` or `DitingApp` and the helper supports read-only `bluetooth-authorization`, `session_meta.permissions` SHALL record `"bluetooth"` (`"granted"`, `"denied"`, `"restricted"`, or `"not_determined"`). When rendering Monitoring coverage, `diting analyze` SHALL print the Bluetooth permission status (`bluetooth permission:` / `蓝牙权限：`), and when `ble` has 0 events while `permissions.bluetooth` is not granted (`denied`, `restricted`, or `not_determined`), the zero-event verdict SHALL read `permission required` (ZH: `需要蓝牙权限`) instead of `none seen`.

#### Scenario: Analyze a log captured without Bluetooth permission
- **WHEN** `session_meta` has `monitors.ble.active = true` and `permissions.bluetooth = "not_determined"`, and the log contains 0 BLE events
- **THEN** `diting analyze` renders `ble: monitored · 0 events → permission required` and `bluetooth permission: not_determined`
- **AND** under `DITING_LANG=zh`, it renders `ble: 监听中 · 0 事件 → 需要蓝牙权限` and `蓝牙权限：等待中`
