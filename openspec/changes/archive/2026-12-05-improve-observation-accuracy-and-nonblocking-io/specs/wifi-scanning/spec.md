## ADDED Requirements

### Requirement: Wi-Fi connection polling SHALL reuse `SCDynamicStore` for IPv4/router reads, preserve 6 GHz bands, and run reroam off the UI loop
`_dynamic_store` SHALL reuse a cached `SCDynamicStore` handle and read interface IPv4 address and default router directly from `State:/Network/Interface/<iface>/IPv4` and `State:/Network/Global/IPv4` (falling back to `ipconfig`/`netstat` only when unavailable). `MacOSWiFiBackend.get_connection()` SHALL preserve an existing CoreWLAN `"6 GHz"` band label when `CachedScanRecord` reports the same channel number. `DitingApp.action_reroam` SHALL execute `force_reroam()` in a worker thread via `asyncio.to_thread`.

#### Scenario: 6 GHz band is preserved when SCDynamicStore reports matching channel
- **WHEN** CoreWLAN reports channel 5 on `"6 GHz"` and `SCDynamicStore` reports channel 5
- **THEN** `Connection.channel_band` remains `"6 GHz"` rather than being overwritten to `"2.4 GHz"`
