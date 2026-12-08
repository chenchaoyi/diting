## ADDED Requirements

### Requirement: Room privacy checkup SHALL verify camera banners, audit gateway security, and detect BLE trackers
`diting checkup` SHALL expand bounded camera port probing with read-only RTSP `OPTIONS` and HTTP `<title>`/`WWW-Authenticate` banner verification, SHALL evaluate nearby BLE advertisements for personal trackers (AirTag/Find My, Samsung SmartTag, Tile, Chipolo, Google FMDN) and BLE spy-cam beacons, and SHALL run a read-only gateway security audit (UPnP IGD port-mapping enumeration, NAT-PMP UDP 5351 probe, risky gateway management ports, and DNS NXDOMAIN hijack check) unless disabled with `--no-gateway` or `--no-ble`.

#### Scenario: RTSP OPTIONS confirmation promotes camera finding to high confidence
- **WHEN** a LAN host has TCP port `554` open and replies with an `RTSP/1.0 200 OK` header
- **THEN** `assess_lan_host_camera()` records the RTSP banner evidence and marks the finding `high` confidence

#### Scenario: Gateway audit reports UPnP port mappings and NAT-PMP exposure
- **WHEN** `diting checkup --json` runs against a gateway with active UPnP IGD mappings or NAT-PMP enabled
- **THEN** the JSON payload includes a `gateway_audit` section listing discovered port mappings, `nat_pmp_enabled`, risky open ports, and DNS check results
