## ADDED Requirements

### Requirement: EventLogger SHALL key association state on connection presence, replay session_meta on rotation, and omit stable_id for model-name ble:vn: keys
`EventLogger.emit_connection_update()` SHALL treat any non-None `Connection` (including redacted `bssid=None`) as associated and only emit `disassociated` when `conn is None`. Log rotation SHALL replay cached `session_meta` into the new file after successful rotation and restore `_bytes_written` on failed rename. `EventLogger._stable_id()` SHALL return `None` for coarse `ble:vn:` model-name keys as well as `ble:vg:` vendor-group keys.

#### Scenario: Transient BSSID redaction does not emit disassociated link_state
- **WHEN** `emit_connection_update()` receives an associated `Connection` with `bssid` followed by a `Connection` with `bssid=None`
- **THEN** no `disassociated` `link_state` event is emitted
