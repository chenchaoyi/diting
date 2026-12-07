## ADDED Requirements

### Requirement: Helper Wi-Fi payloads SHALL surface current association identity (`ssid`, `bssid`, `channel`) and expose a lightweight `connection` subcommand

The Swift helper (`diting-tianer`) SHALL include optional `ssid`, `bssid`, and `channel` fields in the `interface` object of `scan` responses when associated and authorized, and SHALL expose a `connection` subcommand that returns the current interface metadata without running a full network scan.

#### Scenario: `scan` includes current association identity when authorized
- **WHEN** `diting-tianer scan` runs with Location Services granted and Wi-Fi is associated
- **THEN** the response's `interface` object includes `ssid`, `bssid`, and `channel` alongside `name`, `country_code`, and `hardware_address`

#### Scenario: `connection` returns current association identity without scanning
- **WHEN** `diting-tianer connection` runs with Location Services granted
- **THEN** it exits 0 and prints a JSON object containing `schema` and `interface` (`name`, `ssid`, `bssid`, `channel`, `country_code`, `hardware_address`) without calling `scanForNetworks`
