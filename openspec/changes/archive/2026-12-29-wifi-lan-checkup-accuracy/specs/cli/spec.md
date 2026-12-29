# Delta for cli

## ADDED Requirements

### Requirement: Checkup banner completeness, reduced false positives, and idle-aware troubleshoot
`run_room_checkup()` SHALL probe HTTP port 80 banners and ONVIF responder IPs, SHALL suppress co-located hidden VAPs when `>= 1` named SSID shares the same `/44` radio and channel, SHALL assign `confidence="medium"` to distant (`< -85 dBm`) BLE trackers, and `assess_gateway_audit()` SHALL NOT mark UPnP IGD with 0 active port mappings as `verdict="findings"`. `troubleshoot` SHALL skip the low `tx_rate` warning when `tx_rate_idle=True`, SHALL surface missing monitor coverage in log mode, and SHALL localize `RSSI` and `SNR` check summaries in ZH.

#### Scenario: UPnP IGD with zero active port mappings keeps gateway audit clear
- **WHEN** `assess_gateway_audit()` receives `upnp_igd_found=True` and `upnp_mappings=()` with no risky ports, no NAT-PMP, and no DNS hijacking
- **THEN** `report.verdict == "clear"` and `report.findings == ()`
