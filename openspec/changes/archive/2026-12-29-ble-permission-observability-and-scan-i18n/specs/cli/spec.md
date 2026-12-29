## ADDED Requirements

### Requirement: `checkup` SHALL report non-granted or unavailable BLE permission as an explicit note
When `diting checkup` includes BLE probing and observes zero BLE devices because Bluetooth permission is `not_determined`, `denied`, or `restricted`, or because the helper is `incompatible`, `unavailable`, or reports an error (such as Bluetooth powered off), `run_room_checkup()` SHALL append a clear English diagnostic string to `CheckupReport.errors` rather than silently reporting zero BLE devices. Human output SHALL display this note localized for the active language while `--json` SHALL keep the stable English message.

#### Scenario: Checkup run with ungranted Bluetooth permission
- **WHEN** `diting checkup` runs on macOS where `diting-tianer.app` has Bluetooth authorization `not_determined` and zero BLE devices are observed
- **THEN** `CheckupReport.errors` includes a `BLE scan unavailable: Bluetooth permission not_determined ...` note guiding the user to run `diting setup`
- **AND** `diting checkup --json` emits the English note while `DITING_LANG=zh diting checkup` renders the localized Chinese note

#### Scenario: Checkup run with Bluetooth powered off
- **WHEN** `BLEPoller` reports `permission_state == "error"` and zero BLE devices are observed
- **THEN** `CheckupReport.errors` includes a `BLE scan unavailable: Bluetooth powered off or helper exited with error` note
