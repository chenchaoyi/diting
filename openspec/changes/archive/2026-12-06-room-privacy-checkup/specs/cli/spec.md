## ADDED Requirements

### Requirement: CLI SHALL provide `checkup` for explicit room-privacy and hidden-camera inspection
The CLI SHALL register `checkup` as a canonical verb accepting `--json`, `--no-ports`, `--no-wifi`, and `--duration D`. When invoked, `diting checkup` SHALL perform an explicit on-demand room privacy checkup combining:
- local LAN inventory sweep + ONVIF WS-Discovery (UDP `239.255.255.250:3702`) + optional bounded camera TCP port checks (`554`, `8554`, `1935`, `8000`, `37777`, skipped when `--no-ports` is passed), and
- optional nearby Wi-Fi scan inspection for spy-camera direct-AP SSID patterns and very close-range hidden SSIDs (skipped when `--no-wifi` is passed).

Under `--json`, stdout SHALL emit a single JSON object containing `verdict` (`"clear"` or `"findings"`), `lan_hosts_scanned`, `wifi_aps_scanned`, `onvif_devices`, `lan_findings`, `wifi_findings`, `errors`, and `limitations` (explicitly noting that offline SD-card or cellular cameras cannot be detected over LAN/Wi-Fi). `diting checkup --help` SHALL NOT import `diting.macos_backend` or trigger scene auto-detection.

#### Scenario: Machine-readable checkup with camera finding
- **WHEN** the user runs `diting checkup --json` and a LAN host responds to ONVIF WS-Discovery or exposes camera ports/fingerprints
- **THEN** stdout is a single JSON object with `"verdict": "findings"`, populated `lan_findings` with `confidence` and `reasons`, non-empty `limitations`, and exit code `0`

#### Scenario: Clear checkup without Wi-Fi or port probing
- **WHEN** the user runs `diting checkup --no-ports --no-wifi --json` on a clean subnet
- **THEN** Wi-Fi scanning and TCP port probes are skipped, `"verdict": "clear"` is emitted, and exit code is `0`

#### Scenario: Unknown option is a usage error
- **WHEN** the user runs `diting checkup --bogus`
- **THEN** stderr reports the unknown option and the process exits `2`
