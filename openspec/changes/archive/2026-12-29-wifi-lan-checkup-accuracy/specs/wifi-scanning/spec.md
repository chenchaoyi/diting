# Delta for wifi-scanning

## ADDED Requirements

### Requirement: Beacon IE preservation, transitional security compatibility, and bonded 5 GHz recommendations
`_merge_current()` SHALL preserve Beacon IE fields (`bss_load_pct`, `bss_station_count`, `supports_802_11r/k/v`) from the matching scan row; `_link_score()` SHALL treat compatible transitional security families (`WPA3 Transition` ↔ `WPA2 Personal`/`WPA3 Personal`) without a different-security penalty; `_helper.py:_SECURITY` SHALL mirror all CoreWLAN security values; `macos_backend.py:_PHY_MODE` SHALL map `7` to `"802.11be"`; and `_recommended_channel()` on 5 GHz SHALL account for bonded 40/80/160 MHz channel blocks.

#### Scenario: Transitional WPA3 sibling AP receives no different-security penalty
- **WHEN** the active connection reports `"WPA3 Transition"` and a sibling same-SSID BSSID reports `"WPA3 Personal"`
- **THEN** `_link_score()` does not deduct 15 points or append `"different security"`
