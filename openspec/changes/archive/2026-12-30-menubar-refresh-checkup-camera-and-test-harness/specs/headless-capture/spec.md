## ADDED Requirements

### Requirement: Daemon status publishing SHALL initialize post-setup connection state before writing `daemon-status.json`
`CaptureEngine` SHALL expose an idempotent `prepare()` phase that queries the initial Wi-Fi association (`startup_conn`) and companion pairing state before `diting daemon` writes its first `daemon-status.json` snapshot, and `diting daemon` SHALL trigger a debounced (`<= 1.0 s`) status snapshot update whenever Wi-Fi association or gateway/WAN latency transitions occur so consumers never observe a false startup `"disassociated"` window when Wi-Fi is connected.

#### Scenario: Associated Mac writes `"associated"` on the very first `daemon-status.json` snapshot
- **WHEN** `diting daemon` starts while the Mac is associated to `"OfficeNet"`
- **THEN** the initial `daemon-status.json` written on startup already carries `"link_state": "associated"` and `"ssid": "OfficeNet"`
