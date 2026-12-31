# familiarity-store Specification

## Purpose
Persistent per-device familiarity baseline (`new`, `recurring`, `habitual`) across sessions using stable wireless identities to separate novelty from background churn.

## Requirements

### Requirement: The familiarity store SHALL key entities by stable, authoritative identity
The store SHALL key each entity by a stable, non-spoofable identity, never a
user-controllable name. BLE uses a ladder, strongest per-device identity first:
the manufacturer payload (`manufacturer_hex`, non-Apple); else a per-device id
decoded from a known service-data schema (e.g. the MAC embedded in a MiBeacon
`FE95` frame); else `(vendor_id, name)`; else — as a last resort when the device
was authoritatively attributed to a manufacturer (via OUI / SIG company-id /
member-UUID / service-data UUID) but carries none of those per-device tokens — a
coarse vendor GROUP key. It SHALL NEVER use the rotating UUID, and the
vendor-group key is recurrence grouping, not a per-device or trust claim. Wi-Fi
APs are keyed by BSSID; LAN hosts by MAC; Bonjour by announced service identity.
Records SHALL carry first-seen-ever, last-seen, total sightings, the set of
distinct days seen, and a typical dwell estimate.

#### Scenario: BLE keyed by payload, not rotating UUID
- **WHEN** the same physical BLE device is observed under two rotated UUIDs with the same manufacturer payload
- **THEN** both update one familiarity record (keyed by the payload), not two

#### Scenario: Service-data device keyed by its embedded per-device id
- **WHEN** a payload-less, name-less device advertising a recognised service-data schema (e.g. MiBeacon `FE95` with the MAC-included bit set) is observed under two rotated UUIDs
- **THEN** both update one familiarity record keyed by the service-data per-device id (the embedded MAC), not two, and not `None`

#### Scenario: Authoritatively-attributed device without a per-device token folds into a vendor group
- **WHEN** a device carries no manufacturer payload, no per-device service-data id, and no name, but was confidently attributed to a vendor
- **THEN** it updates a coarse vendor-group familiarity record (first sighting `first_time`, later ones `habitual`) rather than being left unclassified

#### Scenario: Name is never the key
- **WHEN** a Bonjour service or BLE device carries a display name
- **THEN** the familiarity key is the service identity / payload / service-data id / address / vendor group — the spoofable name is not used as the key

### Requirement: The store SHALL derive a familiarity class from observation history
On a sighting the store SHALL classify the entity as `first_time` (no prior
record), `habitual` (seen across at least a threshold of distinct days),
`returning` (was habitual and absent beyond a gap threshold, now seen again),
or `occasional` (seen before but not yet habitual), classifying against the
state BEFORE the current sighting is folded in. Thresholds SHALL be fixed,
documented defaults.

#### Scenario: Habitual after repeated days
- **WHEN** an entity has been seen on at least the habitual day-count threshold of distinct days
- **THEN** its class is `habitual`

#### Scenario: Returning after a long absence
- **WHEN** a previously-habitual entity is seen again after more than the returning-gap threshold of absence
- **THEN** its class is `returning`

### Requirement: The store SHALL persist, stay bounded, and read fail-soft
The store SHALL persist across sessions to a git-ignored local file (default
path with an env override), updated in memory and flushed periodically and on
clean shutdown. Reading SHALL be fail-soft — a corrupt file or record is skipped,
never raising. The store SHALL be bounded: capped at a maximum entity count and
aging out entities unseen beyond a retention threshold, so it cannot grow
without limit. It SHALL be constructible with an injected path for hermetic
testing without a real environment.

The store SHALL tolerate any mix of offset-naive and offset-aware timestamps
across observe, classify, prune, and flush without raising, normalizing naive
values as local time at its boundary (on observe and on read-back), so that
already-persisted naive records heal on load without a migration. Both the
periodic and the shutdown flush SHALL be fail-soft — a store error degrades
the baseline, never the monitor.

#### Scenario: Corrupt record is skipped
- **WHEN** the store file contains a malformed record among valid ones
- **THEN** the load returns the valid records and skips the corrupt one without throwing

#### Scenario: Aged-out and capped
- **WHEN** entities have not been seen beyond the retention threshold, or the count exceeds the cap
- **THEN** the persisted store drops the stalest entities to stay within bounds

#### Scenario: Mixed naive and aware sightings survive a flush
- **WHEN** one entity is observed with an offset-naive timestamp and another with an offset-aware timestamp, and the store is then flushed
- **THEN** the flush completes without raising and both records persist with offset-aware local timestamps

#### Scenario: Persisted naive record heals on load
- **WHEN** the store file contains a record whose `last_seen` is an offset-naive ISO string
- **THEN** loading, classifying against, and pruning that record treat the timestamp as local time without raising

### Requirement: Familiarity store SHALL default to `~/.config/diting/` with CWD fallback and `0600` atomic writes
When `DITING_FAMILIARITY_STORE` is unset, `default_store_path()` SHALL resolve to `~/.config/diting/diting-familiarity.json` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./diting-familiarity.json` in CWD when the config-dir file does not exist. `FamiliarityStore.flush()` SHALL atomically write the store file with mode `0600` using a unique temporary file in the same directory.

#### Scenario: Fresh familiarity store defaults to config dir with 0600 permissions
- **WHEN** `DITING_FAMILIARITY_STORE` is unset and no legacy CWD file exists
- **THEN** `default_store_path()` resolves to `~/.config/diting/diting-familiarity.json` and `flush()` persists it atomically with `0600` permissions

### Requirement: Anonymous Apple Continuity devices SHALL NOT collapse into a single familiarity key, and day buckets SHALL use local timezone
`familiarity_key("ble", ...)` SHALL require a non-empty `name` to emit a `ble:vn:` key and SHALL return `None` for anonymous Apple Continuity advertisements (`vendor_id == 0x004C` with no `service_data_id` and no `name`) rather than collapsing every unknown Apple device into `ble:vn:76/` or `ble:vg:Apple, Inc.`. Named Apple devices (`vendor_id == 0x004C` with a non-empty `name`) SHALL continue to resolve to `ble:vn:76/<name>`.

`FamiliarityStore` SHALL normalize all observed and loaded timestamps to the host's local timezone (`dt.astimezone()`) so distinct-day bucketing is consistent across UTC-aware pollers (BLE/Bonjour/LAN) and local-naive pollers (Wi-Fi).

#### Scenario: Anonymous Apple Continuity advertisement returns None
- **WHEN** `familiarity_key("ble", manufacturer_hex="4c00120200010000", vendor_id=0x004C, name=None, vendor="Apple, Inc.")` is called
- **THEN** it returns `None` so distinct anonymous Apple devices are never merged into one habitual record

#### Scenario: Named Apple peripheral retains its vendor-name key
- **WHEN** `familiarity_key("ble", vendor_id=0x004C, name="Magic Keyboard")` is called
- **THEN** it returns `"ble:vn:76/Magic Keyboard"`

#### Scenario: UTC-aware sighting buckets on local calendar day
- **WHEN** an aware timestamp in UTC crosses midnight relative to the host's local timezone
- **THEN** `observe_seen` records the local calendar date (`ts.astimezone().date().isoformat()`) in `record.days`

### Requirement: FamiliarityStore SHALL persist user trust and mute state backward-compatibly
`FamiliarityStore` SHALL support `mark_trusted(key)`, `is_trusted(key)`, `mute(key_or_code, duration_s)`, and `is_muted(key_or_code)`, persisting optional `trusted` and `muted_until` fields in `diting-familiarity.json` while reading legacy files without those keys cleanly. Trusted entities SHALL classify as `habitual`.

#### Scenario: Trusted device persists across store reload
- **WHEN** `store.mark_trusted("lan:aa:bb:cc:dd:ee:ff")` is called and flushed, then reloaded into a new `FamiliarityStore`
- **THEN** `is_trusted("lan:aa:bb:cc:dd:ee:ff")` is `True` and `observe_seen()` classifies it as `habitual`

### Requirement: Static decoded BLE sub-identities and exclusion of coarse vendor groups from stable_id
`familiarity_key("ble", ...)` SHALL prefer static decoded sub-identities (`service_data_id`, Ruuvi MAC, iBeacon `(uuid, major, minor)`) over raw dynamic `manufacturer_hex` payloads. `EventLogger` SHALL NOT emit a `stable_id` derived from a coarse `ble:vg:<vendor>` vendor-group key so unrelated devices from the same manufacturer are never linked as one physical device.

#### Scenario: Coarse vendor-group key emits familiarity without stable_id
- **WHEN** `EventLogger.emit_ble_device_seen()` logs an unnamed non-Apple device whose familiarity key resolves to `ble:vg:Samsung`
- **THEN** `familiarity` is recorded, while `stable_id` is omitted from the emitted event payload

### Requirement: FamiliarityStore SHALL persist user aliases and tri-state trust classifications
`FamiliarityStore` SHALL support persisting an optional user `alias` and a
tri-state `trust_state` (`confirmed` / `unconfirmed` / `suspicious`) per stable
entity key while remaining backward-compatible with legacy `trusted: true`
records. Entities with an alias or explicit `trust_state` SHALL be pinned
against retention pruning, and `build_lan_snapshot_payload` SHALL attach saved
`alias` and `trust_state` metadata to matching LAN hosts.

#### Scenario: Setting an alias and suspicious state survives reload and pruning
- **WHEN** `set_alias("lan:aa:bb:cc:dd:ee:01", "Living Room TV")` and `set_trust_state("lan:aa:bb:cc:dd:ee:01", "suspicious")` are flushed and reloaded
- **THEN** `alias_for` returns `"Living Room TV"`, `trust_state_for` returns `"suspicious"`, and `_prune` preserves the record

### Requirement: Familiarity keying SHALL exclude rotating Continuity/CDP and all-zero BLE payloads and auto-confirm local self and gateway LAN hosts
`familiarity_key("ble", ...)` SHALL NOT use raw `manufacturer_hex` as a per-device key for rotating continuity, telemetry, or test company IDs (`0x004C` Apple, `0x0006` Microsoft CDP/Swift Pair, `0x0075` Samsung Continuity, `0x00E0` Google Fast Pair/Nearby, `0x011B` HPE Aruba AP telemetry, `0x012D` Sony, `0x027D` Huawei Share/Nearby, `0x038F` Xiaomi mutating frame counter, `0x079A` OPPO HeyTap, `0x09C6` Honor MagicRing, `0xFFFF` Bluetooth SIG reserved/test) or constant/sparse-zero manufacturer payloads, falling back to `service_data_id`, `(vendor_id, name)`, or coarse vendor group (`ble:vg:<vendor>`) as applicable. `FamiliarityStore` SHALL purge unpinned legacy rotating/non-identifying raw `ble:<hex>` records on load/prune, bound BLE entities under a dedicated per-kind quota so BLE churn never evicts `lan:`/`ap:`/`bonjour:` baselines, skip disk rewrites on clean `flush()` ticks while securing `.lock` files with `0o600`, and persist optional LAN enrichment (`label`, `device_class`, `last_ip`, `scenes_seen`, `last_ssid`). `build_lan_snapshot_payload()` SHALL default `trust_state` to `"confirmed"` for `is_self` and `is_gateway` LAN hosts (unless explicitly marked `"suspicious"`), and `build_weekly_report()` SHALL filter single-sighting transient BLE passers-by from `new_ble_count`, scope `unconfirmed_lan_count` / `top_unconfirmed` away from foreign-scene office colleagues when running at `home`, and render readable labels for Private Wi-Fi (locally-administered randomized MAC) hosts.

#### Scenario: Rotating Microsoft CDP beacon does not mint unique per-packet familiarity keys
- **WHEN** two rotated Microsoft CDP BLE advertisements (`vendor_id=0x0006`, `manufacturer_hex="060001092022aaaa..."` and `"060001092022bbbb..."`, `vendor="Microsoft"`) are keyed without a device name
- **THEN** both resolve to the single vendor-group key `"ble:vg:Microsoft"` rather than two distinct `ble:0600...` keys

#### Scenario: Legacy Aruba and Microsoft raw hex bloat self-heals on FamiliarityStore load without evicting LAN baselines
- **WHEN** a persisted `diting-familiarity.json` contains unpinned `ble:1b01...` (`0x011B`) and `ble:0600...` (`0x0006`) keys alongside `lan:` and `ap:` records
- **THEN** opening and pruning `FamiliarityStore` purges the unpinned rotating raw-hex BLE records while retaining every `lan:` and `ap:` record

#### Scenario: Self Mac and default gateway default to confirmed in LAN snapshot and weekly report
- **WHEN** `build_lan_snapshot_payload()` serializes a `LANHost` with `is_self=True` or `is_gateway=True` and no explicit `"suspicious"` override
- **THEN** the emitted host entry carries `"trust_state": "confirmed"` and is excluded from unconfirmed lingering LAN counts
