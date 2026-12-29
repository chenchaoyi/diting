# bluetooth-scanning Specification

## Purpose

Defines the contract for the BLE scanning layer: how raw advertisements
become `BLEDevice` instances, how vendors get resolved, how rotated
identifiers fold into a single visible row, and what the panel shows
when nothing is identifiable. Sits between `macos-helper` (which emits
the JSONL stream) and `ble-decoders` (which interpret payload bytes).

## Requirements

### Requirement: Each helper JSONL line SHALL produce or update exactly one `BLEDevice`
The Python poller SHALL parse one helper JSONL line per call and merge
it into a `dict[identifier, BLEDevice]` keyed by lowercase
peripheral UUID. A line that lacks an `id` SHALL be silently dropped.
A line for a known `id` SHALL update the prior `BLEDevice` with new
fields, preserving carry-forward fields like `vendor_id` and `name`
when the new line omits them.

#### Scenario: Primary advertisement followed by scan response
- **WHEN** the helper emits two lines for the same `id`, the first carrying `manufacturer_id=76` and the second omitting it
- **THEN** the resulting `BLEDevice` retains `vendor_id=76` from the primary, NOT `None` from the scan response

#### Scenario: Malformed JSON line
- **WHEN** a JSONL line fails JSON parsing
- **THEN** the line is dropped silently and processing continues with the next line

### Requirement: Vendor resolution SHALL run a deterministic chain of fallbacks
For each `BLEDevice`, the vendor SHALL be resolved in this order, with
the first hit winning:

1. `manufacturer_id` → SIG Bluetooth company-ID table (4022 entries)
2. `service_uuids` member-UUID → SIG member-UUID table (703 entries) +
   bundled 128-bit member-UUID supplement (Huami / etc.)
3. `service_data` keys → same member-UUID lookup (covers vendors who
   only emit their UUID inside service-data, not service_uuids)
4. `name` → curated regex pattern table (Magic Keyboard, AirPods,
   Mi Band, Jabra Elite, Polar, Garmin, …)
5. Carry-forward from prior `BLEDevice` for the same `id`

#### Scenario: Apple iPhone Nearby Info
- **WHEN** the advertisement carries `manufacturer_id=76`
- **THEN** vendor resolves to "Apple, Inc." via step 1, and steps 2–5 are not consulted

#### Scenario: Mi Band advertising only on FE95 service-data
- **WHEN** the advertisement omits manufacturer_id, and `service_data` has key FE95
- **THEN** vendor resolves to "Xiaomi Inc." via step 3

#### Scenario: User-renamed Magic Keyboard with no advertisement-side payload
- **WHEN** a connected peripheral has name "ccy's Magic Keyboard" and OUI `38:09:fb`
- **THEN** vendor resolves to "Apple, Inc." via OUI lookup; or via name-pattern step 4 if OUI table misses

### Requirement: Connected peripherals SHALL come through a separate code path
Connected-peripheral lines (`{"connected": true, ...}`) SHALL be
routed through `_build_connected_device`, not `_build_device`.
Connected entries SHALL omit `vendor_id` (always None —
`IOBluetoothDevice` doesn't expose manufacturer-data), SHALL use the
BT MAC's OUI for vendor lookup, and SHALL appear in the panel's
"Connected (N)" section above the "Advertising (N)" section.

#### Scenario: Magic Keyboard paired
- **WHEN** the helper emits a connected snapshot containing the Magic Keyboard's BT MAC
- **THEN** the panel's Connected section shows one row with vendor "Apple, Inc.", no RSSI, services from the OUI heuristic

### Requirement: Rotated-identifier merge SHALL fold privacy-rotated rows
The `merge_for_display` step SHALL fold rows that share
`(vendor_id, name)` within an RSSI tolerance window into one visible
row with a `(merged N)` badge, so the user sees the fuzzy-merge
happening rather than wondering where rotated UUIDs went. Modern
devices rotate their per-host UUID for privacy.

#### Scenario: Same iPhone advertising under 4 rotated UUIDs
- **WHEN** the device map contains 4 entries for the same iPhone, all with vendor_id=76, name="ccy iPhone 15 Pro Max", RSSI within ±10 dB
- **THEN** the panel renders one row with `(merged 4)` and the strongest RSSI

#### Scenario: Truly anonymous beacons
- **WHEN** the device map contains 5 rows with vendor=None, name=None, type=None
- **THEN** the merger does NOT fold them — anonymous rows are kept distinct since fold criteria would be vacuous

### Requirement: The panel SHALL distinguish "(anonymous)" from "(unknown)"
A `BLEDevice` SHALL render its vendor cell as `(anonymous)` when it
has zero usable broadcast data (no manufacturer_id, no service UUIDs,
no name, no type, no device_class), and SHALL render `(unknown)` when
it has SOME data but the vendor lookup chain abstained. The
distinction is user-actionable: `(unknown)` rows can be reported as
decoder gaps; `(anonymous)` rows are physical-data limits with no
fix.

#### Scenario: Silent beacon
- **WHEN** an advertisement carries only RSSI and `is_connectable=true`
- **THEN** vendor cell renders `(anonymous)`

#### Scenario: Vendor-private cid
- **WHEN** an advertisement carries `manufacturer_id=58658` (not in SIG table)
- **THEN** vendor cell renders `(unknown)`, and the row counts toward the inspector's "actionable unresolved" bucket

### Requirement: BLE poller SHALL maintain RSSI smoothing for stable sort order
Each `BLEDevice` SHALL carry an exponentially-smoothed RSSI
(`rssi_smooth`) used as the panel's sort key. The display
(`rssi_dbm` column) SHALL show the live latest reading; sort SHALL
NOT swap row order on a single 5-15 dB packet jitter event. EMA
weight SHALL be α=0.4 — fast enough to react to genuine motion in
~3 advertisements, damped enough to ignore packet jitter.

#### Scenario: Stationary device with packet jitter
- **WHEN** a device alternates between RSSI -65 and -78 dBm on consecutive advertisements
- **THEN** `rssi_smooth` stays in a tight band around -70 and the row does NOT jump up and down the panel

### Requirement: Schema-4 raw fields SHALL be plumbed onto `BLEDevice` for downstream decoders
Each `BLEDevice` SHALL carry, when the helper provides them:
`manufacturer_hex` (full mfg-data bytes including cid prefix),
`service_data` (tuple of `(uuid, hex)` pairs),
`tx_power_dbm`,
`solicited_service_uuids`,
`overflow_service_uuids`.
These fields are the only contract the per-protocol decoder layer
relies on. They SHALL be carried forward across scan-response packets
that omit them.

#### Scenario: Scan response without service_data
- **WHEN** a primary advertisement carries `service_data={"FEAA": "..."}` and a follow-up scan response omits service_data
- **THEN** the resulting `BLEDevice` retains the `("FEAA", "...")` tuple from the primary

### Requirement: BLE history SHALL be tracked per-device, capped, and pruned on snapshot churn
Per-device RSSI history SHALL accumulate across scan snapshots in a
separate `BLEHistory` container. Each device's buffer SHALL be capped
(default 60 samples ≈ 2 min of history at 2 s polling). Devices that
fall out of a snapshot SHALL be pruned via `expire(keep_ids)` so a
busy environment churning through random-MAC iPhones cannot leak
history forever.

#### Scenario: Long session with rotating identifiers
- **WHEN** the user runs diting in a busy office for 8 hours with iPhones cycling through 1000 distinct random MACs
- **THEN** `BLEHistory` holds at most ~300 deques (corresponding to currently-visible devices), not 1000

#### Scenario: Connected peripheral
- **WHEN** the snapshot includes a connected Magic Keyboard with `rssi_dbm=None`
- **THEN** `BLEHistory.record` skips the sample silently — no None-tagged entries enter the buffer

### Requirement: BLE Categories diagnostic SHALL exclude protocol-utility GATT services
The aggregate Categories diagnostic row in the BLE view SHALL NOT count the three generic protocol-utility GATT services as device kinds: `1800` (Generic Access), `1801` (Generic Attribute), and `180A` (Device Information). These services are advertised by virtually every BLE peripheral that supports bonding, so including them in the Categories breakdown inflates a top-of-list count that reads like a device-class label but contains no information about what kinds of devices are actually around.

The per-row "Services" column SHALL continue to render these names when a device's UUID list includes them, because in a single device's row they ARE useful detail.

The exclusion is implemented via the `category_only=True` flag on `service_category(uuid, *, category_only)` in `src/diting/ble.py`. Future protocol-utility UUIDs that pollute the Categories row in the same way SHALL be added to the same exclusion set rather than introducing a new filter layer.

#### Scenario: Device Information service excluded from Categories breakdown
- **WHEN** the BLE diagnostic strip computes its Categories row over a snapshot containing 20 devices that advertise `180A`
- **THEN** the Categories row SHALL NOT include `Device Information 20` as a category
- **AND** if those 20 devices also advertise other categorisable services (e.g. `iPhone`, `HID`, `Heart Rate`), those categories SHALL still be counted

#### Scenario: Device Information service still rendered in per-row Services column
- **WHEN** a single BLE row's services column resolves `180A` (without `category_only=True`)
- **THEN** the column SHALL display `Device Information`
- **AND** the BLE detail modal SHALL show `Device Information` in the Services section

### Requirement: `BLEPoller` SHALL emit transition events when devices enter and leave its tracked state
`BLEPoller` SHALL emit `BLEDeviceSeenEvent` when a device's `identifier` graduates from PENDING to PRESENT in its tracked state map. Graduation happens via one of two paths:

- **Bypass path** — the identifier's first observation carries a non-null `name` OR the identifier comes from the `_connected` snapshot. Graduates to PRESENT on the same tick, `BLEDeviceSeenEvent` fires with the original `first_seen` timestamp.
- **Gated path** — the identifier's first observation is anonymous (no helper-given `name`, only `vendor` + RSSI). The identifier enters PENDING with a stored `first_seen` timestamp. On each subsequent tick, the poller checks whether `(now - first_seen) >= presence_gate_s`. When that elapses AND the identifier is still in `_devices`, the identifier graduates to PRESENT and `BLEDeviceSeenEvent` fires with `timestamp = first_seen` (NOT the wall-clock graduation time).

`presence_gate_s` is configurable via `BLEPoller(presence_gate_s=...)`. The default `presence_gate_s` for any given session SHALL be sourced from the active scene: `scene_defaults(get_scene())["ble_presence_gate_s"]`. With the four canonical scenes that resolves to `home=5.0`, `office=15.0`, `public=30.0`, `audit=0.0`. The `home` value (5.0) matches the pre-scene v1.5.0 default — upgrading users who do not pass `--scene` see no behaviour change.

`--ble-presence-gate D` on the CLI SHALL override the scene-derived default — the explicit flag is narrower-scoped and always wins. A value of `0.0` (whether from `--scene audit` or from `--ble-presence-gate 0`) restores the pre-gate "every first-seen identifier fires seen on its first observation" behaviour, including for anonymous adverts; in that case PENDING is bypassed entirely.

Every emitted `BLEDeviceSeenEvent` and `BLEDeviceLeftEvent` SHALL carry `device_type` and `device_class` copied from the cluster representative's `BLEDevice.type` / `BLEDevice.device_class` (the same `BLEDevice` whose `name` / `vendor` already populate the event). When the merger is disabled and events fall back to per-identifier semantics, the values come from that identifier's own `BLEDevice`.

`BLEPoller` SHALL record a session start time at construction and SHALL set `BLEDeviceSeenEvent.at_launch = True` on every advertising-device seen emitted while `(now - started_at) < _LAUNCH_WARMUP_S` (a module-level constant, default 12.0 s); after the window closes `at_launch` SHALL be `False` for all subsequent seens for the rest of the session. Seens sourced from the `_connected` peripheral snapshot SHALL always carry `at_launch = False` regardless of timing — a bonded peripheral present at start is high-signal, never census. `at_launch` SHALL NOT affect graduation, gating, the cluster merger, or `BLEDeviceLeftEvent`; it is purely an annotation for the render layer.

`BLEPoller` SHALL emit `BLEDeviceLeftEvent` when a PRESENT device's `last_seen` falls more than the existing TTL behind the latest snapshot AND the device is then removed from state.

If a PENDING identifier is evicted from `_devices` (TTL elapses) before its presence-gate matures, the poller SHALL emit NO transition events for it — no seen, no left. The identifier returns to INIT silently; a future re-appearance from the same identifier opens a fresh PENDING window.

Subsequent observations of the same identifier in the same session SHALL NOT re-fire `BLEDeviceSeenEvent`.

After a `BLEDeviceLeftEvent` has fired for a given identifier within a session, the poller SHALL emit no further transition events for that identifier in the same session — neither another `BLEDeviceLeftEvent` if the identifier flaps back into `_devices` and is evicted again, nor a fresh `BLEDeviceSeenEvent` if a new advertisement re-introduces it. The identifier is terminal-departed for the rest of the session.

The `BLEPoller.events()` async iterator's union return type SHALL include `BLEDeviceSeenEvent` and `BLEDeviceLeftEvent` alongside the existing `BLEScanUpdate`.

#### Scenario: Named first advert bypasses the presence gate
- **WHEN** an advertisement parses into a BLEDevice with `name = "Magic Keyboard"`, `vendor = "Apple, Inc."`, `identifier` not in `_state`
- **THEN** `BLEDeviceSeenEvent` is yielded on the same `_detect_transitions` tick; the identifier moves directly to PRESENT without entering PENDING

#### Scenario: Seen carries the device's decoded type and class
- **WHEN** a graduating advertisement's `BLEDevice` has `type="Find My target"`, `device_class="iPhone"`
- **THEN** the emitted `BLEDeviceSeenEvent` carries `device_type="Find My target"` and `device_class="iPhone"`

#### Scenario: Seen inside the warmup window is tagged at_launch
- **WHEN** the poller is constructed at t=0 and an advertising device graduates at t=4.0 (with `_LAUNCH_WARMUP_S = 12.0`)
- **THEN** the emitted `BLEDeviceSeenEvent` carries `at_launch=True`

#### Scenario: Seen after the warmup window is not at_launch
- **WHEN** the poller is constructed at t=0 and an advertising device first appears and graduates at t=30.0
- **THEN** the emitted `BLEDeviceSeenEvent` carries `at_launch=False`

#### Scenario: Connected peripheral present at launch is not at_launch
- **WHEN** a connected peripheral is in the `_connected` snapshot at t=2.0 (inside the warmup window)
- **THEN** its `BLEDeviceSeenEvent` carries `at_launch=False` — connected peripherals are never folded into the census

#### Scenario: Anonymous first advert below the gate is silent
- **WHEN** an anonymous advertisement (no `name`, only `vendor`) populates `_devices[ident]` at t=0 with default `presence_gate_s = 5.0`, AND the identifier ages out via TTL at t=4
- **THEN** no `BLEDeviceSeenEvent` is yielded; no `BLEDeviceLeftEvent` is yielded; the identifier leaves `_pending_seen` silently

#### Scenario: Anonymous first advert graduates after the gate elapses
- **WHEN** an anonymous advertisement populates `_devices[ident]` at t=0 with `first_seen = t=0` and `presence_gate_s = 5.0`, AND the device is still in `_devices` at t=5.1 (subsequent adverts kept `last_seen` recent)
- **THEN** `BLEDeviceSeenEvent` is yielded with `timestamp = t=0` (the original first_seen, NOT wall-clock at graduation); the identifier moves from PENDING to PRESENT

#### Scenario: `presence_gate_s = 0` restores no-debounce
- **WHEN** `BLEPoller(presence_gate_s=0.0)` is constructed AND an anonymous advertisement populates `_devices[ident]` for the first time
- **THEN** `BLEDeviceSeenEvent` is yielded on the same tick, with no PENDING state entered

#### Scenario: Scene `office` sources a 15 s gate
- **WHEN** `diting --scene office` is launched with no explicit `--ble-presence-gate`
- **THEN** `BLEPoller.presence_gate_s == 15.0` for the session

#### Scenario: `--ble-presence-gate` overrides scene
- **WHEN** `diting --scene office --ble-presence-gate 5s` is launched
- **THEN** `BLEPoller.presence_gate_s == 5.0` for the session; the scene name remains `office` for session_meta / LLM context

#### Scenario: TTL eviction fires left
- **WHEN** a tracked device's `last_seen` exceeds the BLE TTL relative to the latest snapshot's `now` AND the identifier had previously graduated to PRESENT
- **THEN** `BLEDeviceLeftEvent` is yielded with `seen_for_seconds = last_seen - first_seen`; the entry is removed from `_state`

#### Scenario: Repeated TTL eviction of the same identifier is silent
- **WHEN** an identifier has already emitted a `BLEDeviceLeftEvent` in this session AND a subsequent advertisement re-populates `_devices[ident]` AND TTL later evicts it again
- **THEN** no additional `BLEDeviceLeftEvent` is emitted; no `BLEDeviceSeenEvent` is emitted on the re-appearance either

#### Scenario: Connected peripheral does NOT fire spurious seen events
- **WHEN** a connected peripheral is already tracked AND a subsequent connected-snapshot tick re-asserts its presence
- **THEN** no additional `BLEDeviceSeenEvent` is emitted

### Requirement: The BLE row renderer SHALL substitute `(rotating ID)` for high-entropy local names while preserving the raw value in the detail modal
The BLE row renderer SHALL substitute the locale-stable placeholder `(rotating ID)` for any device whose advertised local name matches a high-entropy rotating-identifier shape, and SHALL preserve the raw value verbatim in the BLE detail modal. The substitution is render-only; the underlying `BLEDevice.name` field SHALL NOT be mutated.

Apple Continuity (Find-My / Handoff / Nearby-Info) and some IoT vendors (Huami / Amazfit / Mi-Band) publish opaque rotating-identifier strings in the BLE local-name slot — for example `NZ1NhvIw3H5T5cSy3kULrJ` (Apple Continuity) or `Z-GM0YXG6A` (Huami serial). These are not human-readable identities and reading them as device names is misleading.

The row renderer SHALL apply a `_looks_like_rotating_id(name)` predicate to the `name` field. The predicate SHALL return `True` if and only if ALL of the following hold:

- `name` is non-empty
- `name` contains no whitespace characters (`\s` per Python regex)
- `name` matches `^[A-Za-z0-9+/=_-]{16,}$` (16+ characters, base64 / hex / underscore / hyphen alphabet only)
- `name` does NOT start with any of: `iPhone`, `iPad`, `Mac`, `AirPods`, `HomePod`, `Apple TV`, `Apple Watch`, `Beats` (case-insensitive prefix match)

When the predicate returns `True`, the row's `name` column SHALL render the locale-stable string `(rotating ID)` (EN catalog) / `(临时标识)` (ZH catalog) in dim italic style — the same style class used for `(anonymous)` / `(unknown)`. The underlying `BLEDevice.name` field SHALL NOT be mutated; the substitution is purely a render-time transform.

The BLE detail modal SHALL surface the raw advertised string under a new `Raw name:` row (EN) / `原始名称:` row (ZH) in the Identity section *whenever the row's display value would differ from the raw helper value* — that is, whenever `_looks_like_rotating_id(d.name)` returns `True`. Users investigating a specific device can still see exactly what the helper reported. The row SHALL be omitted when `BLEDevice.name` is None or empty, and SHALL be omitted when the list already renders the raw value (predicate returned `False`) — the Identity section's existing `name:` row already carries it.

#### Scenario: Apple Continuity rotating identifier
- **WHEN** the helper emits a row with `vendor="Apple, Inc."`, `name="NZ1NhvIw3H5T5cSy3kULrJ"`, no `device_class`
- **THEN** the list row's name column renders `(rotating ID)` in dim italic, AND the detail modal's Identity section includes a `Raw name: NZ1NhvIw3H5T5cSy3kULrJ` row

#### Scenario: Huami serial-shaped name
- **WHEN** the helper emits a row with `vendor="Huami"`, `name="Z-GM0YXG6A"`
- **THEN** the list row's name column renders `(rotating ID)`; the detail modal still surfaces `Raw name: Z-GM0YXG6A`

#### Scenario: Real Apple device prefix is preserved
- **WHEN** the helper emits a row with `name="iPhone"` or `name="ccy iPhone 15 Pro Max"`
- **THEN** the predicate returns `False`; the list row's name column renders the original string; no `Raw name:` row is added to the detail modal (because the list value already matches)

#### Scenario: Short or whitespaced names are preserved
- **WHEN** the helper emits a row with `name="HW Watch GT"` or `name="abc"`
- **THEN** the predicate returns `False` (contains whitespace / fewer than 16 chars); the list row renders the original string

#### Scenario: Connected peripheral with a real device name
- **WHEN** the helper's `retrieveConnectedPeripherals` snapshot lists a Magic Keyboard with `name="ccy's Magic Keyboard"`
- **THEN** the predicate returns `False` (contains whitespace + apostrophe); the connected-section row renders the original string verbatim

#### Scenario: Raw-name row in ZH catalog
- **WHEN** the user runs `DITING_LANG=zh diting` and opens the detail modal on an Apple rotating-ID row
- **THEN** the detail modal's Identity section shows `原始名称: NZ1NhvIw3H5T5cSy3kULrJ` (label from the ZH catalog; value verbatim)

### Requirement: Rotation merge SHALL fuse identifiers sharing an identical manufacturer payload
The transition-event cluster merger SHALL treat two adverts under the same
`(vendor_id, name)` that carry an identical, non-trivial manufacturer-data
payload as the SAME physical device and fuse them into one cluster,
INDEPENDENT of RSSI — because a privacy-rotating device keeps its payload
across MAC/UUID rotations while the signal may drift past the RSSI window. This
payload-equality path SHALL run before the RSSI/services heuristic.

It SHALL exclude Apple (company-id 0x004C), whose Continuity status payloads
are generic (one payload broadcast by many distinct devices and so would
over-merge); SHALL ignore header-only / near-empty payloads (no body beyond the
company-id prefix); and SHALL NOT fuse when the number of concurrently-active
members already sharing the payload exceeds a fixed cap, as a backstop against
any other generic broadcaster.

#### Scenario: Wearable rotation with drifted signal fuses
- **WHEN** a Huami advert rotates to a new UUID with the same manufacturer payload but an RSSI 40 dB from the cluster anchor (outside the ±10 dB window)
- **THEN** it joins the existing cluster (no new seen / left), where the RSSI heuristic alone would have started a fresh cluster

#### Scenario: Distinct same-vendor devices stay separate
- **WHEN** two anonymous same-vendor adverts carry different manufacturer payloads and signals outside the RSSI window
- **THEN** they remain separate clusters — different payload, no fusion

#### Scenario: Apple payloads are not fused
- **WHEN** two Apple adverts share an identical Continuity status payload at different RSSI
- **THEN** payload fusion does NOT apply (Apple is excluded), so generic shared status frames never merge distinct devices

### Requirement: BLE diagnostics counts SHALL be labeled so they reconcile with the list

The BLE diagnostics panel SHALL label its counts so a reader can reconcile them
with the BLE list without ambiguity:

- The visible-device count SHALL be labeled as advertising devices (e.g. `N
  advertising`), not an unqualified "total", because the list footer counts the
  advertising rows together with the separate Connected-peripherals group; the
  Connected count is shown on its own diagnostics row.
- The rotation-fold annotation on the Vendors line SHALL name its unit (e.g.
  `(+N rotations folded)`), since it counts rotating-ID advertisements the
  merger collapsed — not vendors — and an unqualified `(+N folded)` appended to
  the vendor histogram reads as folded vendors.

#### Scenario: Visible count is labeled advertising
- **WHEN** the BLE diagnostics panel renders the visible-device line
- **THEN** the count is labeled as advertising devices, so it plus the Connected-peripherals row reconciles with the list footer

#### Scenario: Fold annotation names its unit
- **WHEN** the merger has collapsed rotating-ID advertisements into visible rows
- **THEN** the Vendors line's fold annotation names the unit (`rotations folded`), so it does not read as folded vendors

### Requirement: Non-Apple payload-equality display merge
`merge_for_display()` SHALL collapse non-Apple BLE devices sharing the same `(vendor_id, name)` and identical non-trivial `manufacturer_hex` (`len >= 8` hex chars) regardless of RSSI separation, capped at `_PAYLOAD_FUSE_MAX_ACTIVE` members per payload so generic payloads fall back to the RSSI heuristic.

#### Scenario: Non-Apple device rotates MAC with >10 dB RSSI shift
- **WHEN** two non-Apple BLE advertisements share `(vendor_id, name)` and identical non-trivial `manufacturer_hex` with RSSIs `-52 dBm` and `-74 dBm`
- **THEN** `merge_for_display()` folds them into a single row with `merged_count == 2` while Apple devices remain subject to the RSSI window

### Requirement: Official Bluetooth SIG Appearance table and expanded vendor UUIDs SHALL be bundled offline
`scripts/update_vendors.py` SHALL fetch official Bluetooth SIG `appearance_values.yaml` into `src/diting/data/bluetooth_appearances.json` (keyed by decimal 16-bit `(category << 6) | subcategory` code) alongside refreshed company ID, member UUID, and GATT service tables, and `scripts/sync_protocol.py` SHALL mirror it to `diting-mobile`. `detect_advertisement()` SHALL additionally classify standard GATT & ecosystem service UUIDs (HID `1812`, Heart Rate `180D`, Fitness `1826`, LE Audio / Auracast `184E`/`1852`/`1853`, Matter `FFF6`, Google Fast Pair `FE2C`, Xiaomi MiBeacon `FE95`, BTHome `FCD2`, SwitchBot `FD3D`, Qingping `FDCD`) when no higher-priority manufacturer format matches.

#### Scenario: Standard HID peripheral with no vendor CID
- **WHEN** an advertisement omits `manufacturer_id` and `name`, and advertises 16-bit service UUID `1812`
- **THEN** `detect_advertisement()` classifies `type="HID peripheral"` instead of `(None, None)`

#### Scenario: Bluetooth SIG Appearance lookup
- **WHEN** `load_appearances()` resolves code `961` (`(0x00F << 6) | 0x01`)
- **THEN** it returns `"Keyboard"`

### Requirement: BLE scan JSON completeness and ephemeral-token familiarity hygiene
`_ble_device_to_dict()` SHALL include `device_class`, `familiarity_key("ble", ...)` SHALL ignore ephemeral rotating Base64 token names, and BLE heuristics SHALL recognize common office accessory brands (`SIBYL`, `Wuqi`) and named device classes (`Keyboard`, `Trackpad`, `Fitness Band`, `Printer`).

#### Scenario: Rotating Base64 app token does not create a disposable familiarity key
- **WHEN** `familiarity_key("ble", vendor_id=0x004C, name="NGNSCTGi1VWQot0QpKQUXGV20")` is evaluated
- **THEN** it returns `None` instead of keying on the rotating token string

### Requirement: Enterprise AP, Audio, Wearable, and Ecosystem BLE Protocols SHALL be decoded and classified
`diting` SHALL include conservative, total decoders for HPE Aruba BLE beacons (`cid 0x011B`), Huawei Nearby (`service_data 0xFDEE`), and Samsung Continuity (`cid 0x0075`), and SHALL exclude `0x011B` and `0x0075` from the generic `manufacturer` fallback decoder. `apple_continuity` SHALL map model ID `0x2720` to `"AirPods Pro 3"`. `detect_advertisement()` SHALL classify:

- Apple Continuity TLV `0x1C` as `"Apple Continuity"`
- HPE Aruba `0x011B` subtype `0x08` as `("Aruba AP beacon", "Access Point")` (and other `0x011B` frames as `("Aruba beacon", "Access Point")`)
- Huawei `0xFDEE` as `("Huawei Nearby", None)`
- Samsung `0x0075` subtype `0x42` (non-SmartTag) as `("Samsung Continuity", None)`
- Huami / Amazfit / Zepp `5A310100/0200/0300` 128-bit UUIDs as `("Amazfit / Zepp", "Wearable")`
- Xiaomi HyperOS `FCC0` / `FDAA` / `FD2D` as `("Xiaomi HyperOS", None)`
- Single-category audio/wearable vendor signatures: Sony (`0x012D`/`FD2A`), Bose (`FEBE`/`FDD2`), Marshall (`0x065A`/`FCCD`), Sennheiser (`FDCE`) as `Audio`; Garmin (`0x0087`) as `Wearable`; OPPO (`0x079A`) as `("OPPO Nearby", None)`.

#### Scenario: AirPods Pro 3 proximity pairing frame
- **WHEN** an Apple `0x004C` Continuity `0x07` frame carries model bytes `27 20`
- **THEN** `decode_all()` emits `apple_proximity.model == "AirPods Pro 3"` and `detect_advertisement()` returns `("AirPods Pro 3", None)`

#### Scenario: HPE Aruba AP BLE beacon
- **WHEN** an advertisement carries `manufacturer_id = 0x011B` with payload starting with `1b0108...`
- **THEN** `decode_all()` emits `aruba.cid == "0x011b"`, `aruba.subtype == "0x08"`, `aruba.frame == "aruba_ap_beacon"` and `detect_advertisement()` returns `("Aruba AP beacon", "Access Point")`

#### Scenario: Huami Amazfit wearable 128-bit service UUID
- **WHEN** an unnamed peripheral advertises service UUID `5A310100-0000-0000-0000-000000000000`
- **THEN** `detect_advertisement()` returns `("Amazfit / Zepp", "Wearable")`

#### Scenario: Huawei FDEE Nearby service data
- **WHEN** an unnamed peripheral advertises `service_data` under UUID `FDEE`
- **THEN** `decode_all()` emits `huawei.service_uuid == "FDEE"` with `huawei.payload_hex` and `detect_advertisement()` returns `("Huawei Nearby", None)`

### Requirement: Digit-less Base64 rotating app tokens SHALL be suppressed by ephemeral-token detection
`is_ephemeral_token_name()` SHALL additionally classify purely alphabetic 20–32 character mixed-case strings with at least 6 case transitions (upper↔lower switches) and no known brand-pattern match as ephemeral tokens, while preserving normal CamelCase product names and vendor-serial names.

#### Scenario: All-letter 25-character Base64 app token
- **WHEN** `is_ephemeral_token_name("NGMeaxtVLKxpmRUpUWHEVroTw")` is evaluated
- **THEN** it returns `True`

#### Scenario: Normal long CamelCase device name is preserved
- **WHEN** `is_ephemeral_token_name("ConferenceRoomSpeaker")` is evaluated
- **THEN** it returns `False`

### Requirement: Unnamed BLE transition cluster type isolation
`BLEPoller` transition clustering SHALL match `merge_for_display` by requiring unnamed advertisements (`name is None`) to match both `type` and `device_class` before joining an existing cluster, and SHALL terminate the helper subprocess if `stop()` races with spawn.

#### Scenario: Unnamed AirTag near unnamed iPhone
- **WHEN** an unnamed AirTag advertises within 10 dB of an active unnamed iPhone cluster
- **THEN** the AirTag is assigned its own cluster rather than collapsing into the iPhone cluster.

### Requirement: Multi-packet BLE advertisement union and specificity preservation
`_build_device()` SHALL deduplicate and union `services`, `solicited_service_uuids`, and `overflow_service_uuids` across consecutive advertisements from the same identifier, SHALL merge `service_data` by normalized UUID key, SHALL preserve Complete Local Names over truncated Shortened Local Names and real names over ephemeral tokens, SHALL classify using the merged fields, and SHALL NOT allow a generic advertisement type to downgrade a more specific hardware model already resolved for that identifier.

#### Scenario: Alternating ADV_IND and SCAN_RSP preserve all services and specific model
- **WHEN** an identifier emits packet 1 with `services=["180A", "180A"]` and `manufacturer_hex` decoding to `AirPods Pro 2`, followed by packet 2 with `services=["180F"]` and a 2-byte `Find My target` payload
- **THEN** the resulting `BLEDevice` has deduplicated `services == ("180A", "180F")`, keeps `type == "AirPods Pro 2"`, and has `device_class == "Audio"`

### Requirement: Anti-overmerge BLE display clustering and authoritative identity fusion
`merge_for_display()` SHALL fuse devices sharing an authoritative static identity (`service_data_identity()` such as MiBeacon MAC, `ruuvi.mac`, or iBeacon `(uuid, major, minor)`) regardless of RSSI, SHALL collapse same-vendor devices with identical non-ephemeral personalized names within `±25 dB`, SHALL NOT collapse concurrently active unnamed devices whose advertising lifespans overlap or whose cryptographic payload discriminators (`ms_cdp.device_hash`, `nearby_info.appleid_hash`, `find_my.key_fragment`) disagree, and SHALL enforce service-UUID Jaccard overlap matching `_fingerprint_matches()`. `_fold_cluster()` SHALL select a sticky earliest-`first_seen` representative identifier so RSSI jitter does not churn `BLEHistory` or TUI selection.

#### Scenario: Simultaneously active office Windows PCs do not collapse into one row
- **WHEN** two unnamed Microsoft CDP beacons with distinct `device_hash` values advertise concurrently over overlapping timestamps within 5 dB of each other
- **THEN** `merge_for_display()` keeps them as 2 separate rows (`merged_count == 1` each)

#### Scenario: Same personalized AirPods name collapses across left/right/case RSSI spread
- **WHEN** two Apple advertisements both carry `name="Alex's AirPods Pro"` at `-35 dBm` and `-47 dBm`
- **THEN** `merge_for_display()` folds them into a single row with `merged_count == 2`

### Requirement: Connected peripheral disconnect and reconnect transitions
`BLEPoller._detect_transitions()` SHALL emit a `BLEDeviceLeftEvent` when a previously seen connected peripheral disappears from `self._connected` and SHALL allow a subsequent reconnection of that identifier to emit a fresh `BLEDeviceSeenEvent`.

#### Scenario: Connected peripheral disconnects and reconnects
- **WHEN** a connected peripheral is seen on tick 1, removed from `_connected` on tick 2, and re-added to `_connected` on tick 3
- **THEN** `BLEPoller` emits `BLEDeviceSeenEvent` on tick 1, `BLEDeviceLeftEvent` on tick 2, and a fresh `BLEDeviceSeenEvent` on tick 3

### Requirement: BLE list sort cycling
The BLE view SHALL support `s` sort cycling across `rssi` (default), `seen` (most recently heard), `vendor`, and `name`, with `s Sort` surfaced in the footer when the BLE view is active.

#### Scenario: Cycling sort mode on the BLE view
- **WHEN** the user is on the BLE view and presses `s`
- **THEN** the BLE list re-sorts to the next sort mode and updates the panel subtitle and status hint

### Requirement: Anonymous BLE presence gate requires sustained observation
The gated path for anonymous advertisements (`name is None`, `presence_gate_s > 0`) SHALL graduate an identifier to PRESENT only when `(dev.last_seen - dev.first_seen).total_seconds() >= presence_gate_s`. A single-packet anonymous ghost whose `last_seen == first_seen` SHALL NOT graduate before TTL eviction and SHALL expire silently with no `BLEDeviceSeenEvent` and no `BLEDeviceLeftEvent`.

#### Scenario: Single-packet anonymous ghost expires silently even when ttl_s > presence_gate_s
- **WHEN** an anonymous device emits a single packet at `t=0` (`first_seen == last_seen == t=0`) with `presence_gate_s=5.0` and `ttl_s=30.0`, and ticks run at `t=6s` and `t=35s`
- **THEN** `BLEPoller` emits zero `BLEDeviceSeenEvent` and zero `BLEDeviceLeftEvent`

### Requirement: Unnamed BLE clustering SHALL distinguish Apple Continuity 0x09/0x16/0x07 payloads and avoid merging generic 2-byte Find My target beacons
`_ble_discriminator()` SHALL extract per-device discriminators from Apple Continuity AirPlay Target (`0x09`), Proximity / Nearby Action (`0x16`), and Proximity Pairing (`0x07`) TLVs. `merge_for_display()` SHALL NOT fuzzy-merge unnamed short-payload `Find My target` beacons lacking a cryptographic `findmy:` key fragment.

#### Scenario: Distinct Apple Proximity and Find My target beacons in an office stay separate
- **WHEN** multiple unnamed `Apple Proximity` (`0x16`) devices carry different 8-byte tokens or multiple short 2-byte `Find My target` beacons share a similar RSSI
- **THEN** `merge_for_display()` keeps each distinct device separate instead of collapsing them into a single `(merged N)` row

### Requirement: BLEPoller SHALL expire departed identifiers after a bounded re-arrival cooldown, clamp cluster dwell, and use layered OUI tables
`BLEPoller._detect_transitions()` SHALL suppress short edge-of-range flaps while expiring `_departed_identifiers` / `_seen_identifiers` entries after `_REARRIVAL_COOLDOWN_S` (600 s) so static-UUID devices emit fresh transitions upon multi-hour return. Cluster departures SHALL clamp `seen_for_seconds >= 0.0` using the cluster's earliest `first_seen` and latest `last_seen`. `_assign_to_cluster()` SHALL skip unnamed short 2-byte `Find My target` beacons, and `BLEPoller` SHALL load layered MA-L/MA-M/MA-S OUI tables.

#### Scenario: Static-UUID BLE device returning after cooldown emits fresh seen event
- **WHEN** a static-UUID BLE peripheral departs (`ble_device_left`) and reappears more than 600 s later
- **THEN** `BLEPoller` emits a fresh `BLEDeviceSeenEvent` while still suppressing short `< 600 s` edge-of-range flaps

### Requirement: BLE classification and cooldown expiry SHALL classify AirPods Find My beacons accurately and prevent back-dated seen events
`detect_advertisement()` SHALL inspect the Apple Find My `0x12` status byte (`(mfg_bytes[start] >> 4) & 0x03`): device kind `3` (AirPods) SHALL classify as `AirPods` (`Audio`) rather than `AirTag` (`Tracker`). `assess_ble_surveillance()` SHALL guard its `"airtag"` / `"find my tracker"` check against non-tracker Apple devices and AirPods `0x12` status frames. `BLEPoller._detect_transitions()` SHALL only expire an active device's `_departed_identifiers` cooldown entry when `(active.first_seen - left_at) >= 600s`, preventing a device that returned inside the cooldown window from later emitting a back-dated `BLEDeviceSeenEvent`.

#### Scenario: Unnamed AirPods 0x12 beacon is not classified as AirTag or flagged as a tracker
- **WHEN** an advertisement carrying `4c00121930...` (status-byte device kind `3`) is parsed via `BLEPoller.update_from_line()` and passed to `assess_ble_surveillance()`
- **THEN** `BLEDevice.type` is `AirPods` (`device_class == "Audio"`) and `assess_ble_surveillance()` returns `None`

#### Scenario: Static-UUID device returning inside 600 s cooldown does not emit a back-dated seen event later
- **WHEN** a device departs at `t0`, returns at `t0 + 30s`, and remains active past `t0 + 600s`
- **THEN** `_detect_transitions()` does not emit a back-dated `BLEDeviceSeenEvent` with timestamp `t0 + 30s`
