# threats Specification

## Purpose
Real-time wireless threat detection engine covering evil-twin APs, security downgrades, and persistent BLE follower patterns.

## Requirements

### Requirement: A threat engine SHALL detect hostile-environment patterns
The system SHALL provide a threat engine that observes the enriched event
stream and emits `critical`-severity `insight` events when the wireless
environment looks hostile. It MUST be hermetic and testable (inject
observations + clock), MUST bound its state, MUST NOT raise on a malformed
payload, MUST ignore `insight`-type payloads, and MUST debounce each
threat per (code, target) with a cooldown. Every detector SHALL key only on
authoritative, hard-to-spoof signals — BSSID, OUI/vendor, disassociation
timing, the rotation-folded device identity — and SHALL NOT treat a
user-controllable name (SSID-as-trust, Bonjour name, hostname) as a trust
anchor.

#### Scenario: Malformed observation is ignored
- **WHEN** a payload missing expected fields is observed
- **THEN** the engine does not raise and emits nothing for it

#### Scenario: A sustained threat fires once per cooldown
- **WHEN** a threat condition holds across many consecutive observations within one cooldown window
- **THEN** the engine emits at most one threat for that (code, target) in that window

### Requirement: evil_twin SHALL flag a same-SSID vendor change
The engine SHALL emit an `evil_twin` threat when the user associates with — or
roams onto — an SSID via an access point whose OUI-derived vendor differs from a
vendor already seen for that SSID in the session. The first vendor observed for
an SSID SHALL NOT fire (no prior to compare against). The detail SHALL identify
the SSID and the conflicting vendors.

#### Scenario: Same SSID, different vendor fires
- **WHEN** the session has seen SSID `cafe` on a `Cisco` AP, and the user then associates with `cafe` on a `Espressif`-vendor AP
- **THEN** an `evil_twin` threat fires naming SSID `cafe` and the new vendor

#### Scenario: First vendor for an SSID does not fire
- **WHEN** SSID `cafe` is associated for the first time this session
- **THEN** no `evil_twin` threat fires

#### Scenario: Same SSID, same vendor does not fire
- **WHEN** the user roams within SSID `cafe` between two APs of the same vendor
- **THEN** no `evil_twin` threat fires

### Requirement: deauth_storm SHALL flag a tight burst of disconnects
The engine SHALL emit a `deauth_storm` threat when disassociations exceed a
threshold within a tight window — distinct from, and tighter than, the
operational `repeated_disassociates` insight. The detection SHALL be honestly
framed as inferred from `link_state` transitions, not from observed 802.11
deauthentication frames.

#### Scenario: A tight disconnect burst fires
- **WHEN** four or more `link_state` disassociations occur within the tight window
- **THEN** a `deauth_storm` threat fires reporting the count

#### Scenario: Slow disconnects do not storm
- **WHEN** three disassociations are spread across ten minutes
- **THEN** no `deauth_storm` threat fires (the slower `repeated_disassociates` insight covers that)

### Requirement: follows_you SHALL flag an unfamiliar device across locations
The engine SHALL emit a `follows_you` threat when an *unfamiliar*
(`first_time` / `occasional`) BLE device is observed in two or more distinct
location epochs within one session, where a `network_change` advances the epoch.
A habitual device SHALL NOT fire.

#### Scenario: An unfamiliar device that persists across a network change fires
- **WHEN** an unfamiliar BLE identifier is seen, a `network_change` occurs, and the same identifier is seen again
- **THEN** a `follows_you` threat fires for that identifier reporting the location count

#### Scenario: A habitual device does not fire
- **WHEN** a `habitual` BLE device is seen across several network changes
- **THEN** no `follows_you` threat fires

### Requirement: security_downgrade SHALL flag a weaker cipher on a known SSID
The engine SHALL emit a `security_downgrade` threat when the user associates
with an SSID at a cipher weaker than the strongest already seen for that SSID
this session, ranked open < WEP < WPA < WPA2 < WPA3. The first association to an
SSID sets the baseline and SHALL NOT fire; an unrankable / absent cipher SHALL
be skipped (never guessed). It SHALL key on the authoritative cipher, never
trusting the SSID as identity, and the detail SHALL report the SSID and the
prior + current cipher.

#### Scenario: Weaker cipher on a known SSID fires
- **WHEN** SSID `cafe` was seen this session at `WPA2 Personal`, then re-associates at `None` (open)
- **THEN** a `critical` `security_downgrade` threat fires with detail reporting `cafe`, `was` `WPA2 Personal`, `now` `None`

#### Scenario: First association sets the baseline
- **WHEN** SSID `cafe` is associated for the first time this session
- **THEN** no `security_downgrade` threat fires

#### Scenario: Same-or-stronger cipher does not fire
- **WHEN** SSID `cafe` re-associates at the same or a stronger cipher than before
- **THEN** no `security_downgrade` threat fires

#### Scenario: Unrankable cipher is skipped
- **WHEN** an association carries a cipher string the ranker does not recognise
- **THEN** the engine does not fire and does not raise

### Requirement: ThreatEngine SHALL detect security downgrades on roam and ignore VPN-only router jitter for follows_you epochs
`ThreatEngine.observe()` SHALL evaluate `security_downgrade` on `roam` events carrying a `security` field in addition to `link_state`. A `network_change` event where `previous_ssid`/`new_ssid` and `previous_bssid`/`new_bssid` are present and unchanged (VPN tunnel flap on the same physical AP) or where `previous_router_ip == new_router_ip` SHALL NOT advance the `follows_you` location epoch.

#### Scenario: Same-AP VPN router flip does not trigger follows_you
- **WHEN** an unfamiliar BLE device is seen before and after a `network_change` whose SSID and BSSID are unchanged
- **THEN** `ThreatEngine` does not advance the location epoch and does not fire `follows_you`

### Requirement: InsightEngine SHALL ignore at_launch arrivals for new_device_cluster
`InsightEngine.observe()` SHALL skip arrival events stamped `at_launch: true` so launching diting in a populated room does not fire a spurious `new_device_cluster` insight.

#### Scenario: Launch census does not fire new_device_cluster
- **WHEN** 5 `first_time` nearby BLE arrivals arrive with `at_launch: true`
- **THEN** `InsightEngine.collect()` does not emit `new_device_cluster`

### Requirement: Track separated personal trackers across epochs without coarse vendor false positives
`ThreatEngine` SHALL track separated personal trackers (`AirTag`, `SmartTag`, `Tile`, `Chipolo`, `Google Find My tracker`) across location epochs even when Apple `0x004C` omits `familiarity`, and SHALL NOT alert `follows_you` on coarse vendor-group identities.

#### Scenario: Separated AirTag seen across two location epochs fires follows_you
- **WHEN** an unnamed `AirTag` (`device_type="AirTag"`, `familiarity=None`) is observed under a stable identifier across two distinct network epochs
- **THEN** `ThreatEngine.collect()` emits a `critical` `follows_you` insight

### Requirement: InsightEngine SHALL discard arrivals inside the network_change grace window and ThreatEngine SHALL track active BLE presence safely
`InsightEngine.observe()` SHALL drop `first_time` arrivals whose timestamp falls within `_NETWORK_CHANGE_GRACE_S` after `_last_network_change` so baseline new-subnet discovery cannot trigger delayed `new_device_cluster` alerts. `ThreatEngine` SHALL guard against non-string `device_type` values and provide `observe_active_ble()` for continuously carried BLE devices across `network_change` epochs.

#### Scenario: New-subnet arrivals during grace window do not fire delayed new_device_cluster
- **WHEN** three `first_time` LAN arrivals occur 5 s after a `network_change`
- **THEN** `InsightEngine.collect()` at `t + 40 s` does NOT fire `new_device_cluster`

### Requirement: Headless `CaptureEngine` SHALL feed active BLE devices into `ThreatEngine` on `network_change`
`CaptureEngine._fire_network_change()` SHALL mirror the TUI by forwarding currently active BLE device payloads to `self._threat_engine.observe_active_ble()`, so continuously carried trackers trigger `follows_you` in headless `diting stream` and `diting capture` sessions without requiring TTL expiry.

#### Scenario: Headless network_change updates ThreatEngine with active BLE devices
- **WHEN** `CaptureEngine` observes an active tracker in `_latest_ble` and fires `_fire_network_change()`
- **THEN** `ThreatEngine.observe_active_ble()` records the tracker in the new location epoch

### Requirement: Following-device threat insights SHALL include ordered place breadcrumbs and trustable BLE keys
`ThreatEngine` SHALL record ordered network/scene breadcrumbs (`ssid`, `scene`, `ts`) across location epochs and include `places` plus any non-rotating `trust_key` in `follows_you` insight details so consumers can display which places the device traversed and allow 1-tap trust/ignore of personal gear.

#### Scenario: Device seen across three network epochs emits ordered places list
- **WHEN** an unfamiliar BLE device or tracker is observed across multiple network epochs (`Home-5G` → `Cafe-WiFi` → `Office-5G`)
- **THEN** the resulting `follows_you` insight includes the device display label in its localized summary, ordered `places` breadcrumbs in `detail`, and a `trust_key` when a stable fingerprint is available
