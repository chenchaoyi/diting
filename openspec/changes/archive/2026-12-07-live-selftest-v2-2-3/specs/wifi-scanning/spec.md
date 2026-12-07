## ADDED Requirements

### Requirement: `MacOSWiFiBackend` SHALL resolve current SSID/BSSID via the granted helper when in-process CoreWLAN and `SCDynamicStore` are redacted

When direct CoreWLAN and `SCDynamicStore` both return redacted `ssid`/`bssid` while `diting-tianer` is installed, `MacOSWiFiBackend` SHALL fall back to cached helper `interface` metadata (or a bounded `connection` helper probe) and report `permission_state() == "granted"` when the helper returns an unredacted BSSID.

#### Scenario: One-shot `status` resolves SSID and BSSID via helper
- **WHEN** in-process `CWInterface.bssid()` and `SCDynamicStore` both return `None`, and `diting-tianer connection` returns an unredacted `ssid` and `bssid`
- **THEN** `MacOSWiFiBackend.get_connection()` populates `ssid` and normalized `bssid`, and `permission_state()` returns `"granted"`

#### Scenario: Helper scan keeps current association identity fresh without extra probes
- **WHEN** `MacOSWiFiBackend.scan()` receives `interface.ssid` and `interface.bssid` matching the active channel
- **THEN** subsequent `get_connection()` calls reuse the cached identity without spawning `diting-tianer connection`
