# headless-capture Specification Delta

## ADDED Requirements

### Requirement: CaptureEngine and daemon status SHALL treat TCC-redacted Wi-Fi connections as associated
When `MacOSWiFiBackend.get_connection()` returns a non-null `Connection` whose `ssid` and `bssid` are `None` due to macOS Location Services TCC redaction, `CaptureEngine.snapshot_status()` and `OutageTracker.observe_link_state()` SHALL classify `link_state` as `"associated"` rather than `"disassociated"`, and `DitingApp` SHALL suppress duplicate on-disk `OutageStore` writes while an external `diting daemon` holds `daemon.lock`.

#### Scenario: Redacted SSID connection reports associated link_state without false outage
- **WHEN** `CaptureEngine` observes `Connection(ssid=None, bssid=None, rssi_dbm=-47, router_ip="11.10.128.1")`
- **THEN** `snapshot_status()["link_state"]` is `"associated"` and `OutageTracker` does not start a `"disassociated"` outage
