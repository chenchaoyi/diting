# cli Delta Specification

## ADDED Requirements

### Requirement: Room checkup SHALL report unavailable verdict when all sensors fail
When every requested checkup sensor yields zero scanned items and one or more errors were recorded, `run_room_checkup()` SHALL set `CheckupReport.verdict` to `"unavailable"` rather than `"clear"`, and human CLI output SHALL suppress the `"No networked cameras or suspicious spy-camera APs detected."` reassurance line.

#### Scenario: All sensors fail during room checkup
- **WHEN** `run_room_checkup()` completes with zero LAN hosts, zero ONVIF devices, zero Wi-Fi APs, zero BLE devices, unavailable gateway audit, and at least one error
- **THEN** `report.verdict` is `"unavailable"` and human output prints the unavailable verdict without claiming no cameras were detected

### Requirement: CLI argument parsing SHALL validate empty sensor lists and duration flags consistently
`diting checkup --duration` SHALL reject missing or flag-like values (such as `--duration --json`), `diting calibrate --duration` SHALL accept duration suffixes (`Ns`/`Nm`/`Nh`) via `_parse_duration_seconds`, `diting stream --sensors` SHALL reject empty-after-splitting lists such as `",,,"` with exit code 2, and `diting setup` SHALL exit with code 130 on `KeyboardInterrupt`.

#### Scenario: Checkup duration followed immediately by another flag
- **WHEN** the user runs `diting checkup --duration --json`
- **THEN** the CLI exits with status 2 and emits an invalid-duration error

#### Scenario: Empty comma-only sensors list
- **WHEN** `_parse_sensors(",,,")` is invoked
- **THEN** it fails with a usage error instead of silently falling back to defaults
