## ADDED Requirements

### Requirement: `diting scan` human output SHALL sort by signal and display decoded BLE identity, `diting capture` SHALL accept positional session names, and `diting checkup` SHALL localize human output and suppress co-located multi-SSID hidden VAPs

The CLI SHALL sort human-readable `diting scan` rows by signal strength and render decoded BLE identity, accept optional positional session names in `diting capture status|stop|tail`, suppress co-located enterprise multi-SSID hidden VAP false positives in `run_room_checkup`, and localize `diting checkup` human output while keeping `--json` English.

#### Scenario: `diting scan --wifi` and `--ble` human output is sorted and readable
- **WHEN** a user runs `diting scan --wifi` or `diting scan --ble` without `--json`
- **THEN** Wi-Fi rows are ordered by RSSI descending with `(hidden)` for blank SSIDs and channel/band metadata, and BLE rows show decoded vendor/type/device-class labels instead of raw CoreBluetooth UUIDs

#### Scenario: `diting capture` accepts positional session names for `status`, `stop`, and `tail`
- **WHEN** a user runs `diting capture status <name>`, `diting capture stop <name>`, or `diting capture tail <name>` without `--name`
- **THEN** the command resolves `<name>` identically to `--name <name>`

#### Scenario: `diting checkup` suppresses co-located enterprise hidden VAPs and translates ZH output
- **WHEN** a hidden BSSID shares its 11-hex-digit physical-AP prefix and channel with two or more named SSIDs in the same scan
- **THEN** `run_room_checkup` does not flag that hidden VAP as a standalone spy-camera AP, and `diting --lang zh checkup` renders localized reasons and timeout notes in human output while keeping `--json` keys and strings English
