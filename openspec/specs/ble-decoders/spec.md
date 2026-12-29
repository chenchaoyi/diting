# ble-decoders Specification

## Purpose

Defines the contract for the per-protocol decoder framework that turns
`BLEDevice.manufacturer_hex` / `service_data` raw bytes into structured,
human-readable fields. The detail modal consumes the decoded output;
future per-protocol UI views (sensor dashboards, beacon URL launchers)
will consume the same surface. Decoders are extension points, not
consumers — adding a new vendor-specific decoder MUST NOT touch the
modal.

## Requirements

### Requirement: Decoders SHALL be registered functions taking a `BLEDevice` and returning a dict
Each decoder SHALL be a callable with the signature
`decode(d: BLEDevice) -> dict[str, Any] | None` and SHALL register
itself via the `@register` decorator at import time. The registry
is a flat module-global list; order of registration determines order
of execution but the framework SHALL NOT depend on order for
correctness — multiple decoders on the same device produce a
key-merged dict.

#### Scenario: Adding a new decoder
- **WHEN** a contributor creates `src/diting/decoders/foo.py` with `@register def decode(d): ...`
- **THEN** importing the package picks up `foo.py` and `decode_all` includes its output

### Requirement: Decoders SHALL never raise on malformed input
A decoder receiving a `BLEDevice` with truncated or junk bytes SHALL
return `None` (or an empty dict), NEVER raise. The framework's
`decode_all` catches exceptions defensively as a backstop, but
decoders SHALL be written defensively — exception-as-flow is a bug,
not a feature.

#### Scenario: Truncated iBeacon payload
- **WHEN** `manufacturer_hex` length is 8 bytes (less than the iBeacon-required 25)
- **THEN** `ibeacon.decode` returns `None`, no exception propagates

#### Scenario: Decoder bug raises
- **WHEN** a buggy decoder raises ValueError on an edge case
- **THEN** `decode_all` swallows the exception and continues with the remaining decoders; the rest of the modal renders normally

### Requirement: Output keys SHALL be protocol-namespaced
Every key in a decoder's output dict SHALL be prefixed with the
protocol name and a dot: `ibeacon.uuid`, `eddystone.url`,
`nearby_info.status_hex`, `swift_pair.model`, `ruuvi.temperature_c`,
etc. The detail modal groups output by prefix when rendering.

#### Scenario: Two decoders fire on the same device
- **WHEN** an Apple advertisement chains Handoff + Nearby Info subtypes
- **THEN** the merged dict has both `handoff.activity_id=...` and `nearby_info.status_hex=...`, and the modal renders them under separate sub-headings

### Requirement: Bundled decoders SHALL cover the public-spec protocols seen in real environments
The decoder package SHALL ship at least:

- `ibeacon` — Apple iBeacon (manufacturer-data type 0x02 0x15) →
  UUID, major, minor, tx_power
- `eddystone` — Google Eddystone (FEAA service-data) → frame
  (UID/URL/TLM/EID), URL expansion, namespace+instance, battery /
  temp / ad_count / uptime
- `apple_continuity` — Apple Continuity subtypes (Nearby Info 0x10,
  Find My 0x12, Handoff 0x0C) → status / class / appleid_hash /
  clipboard / activity_id; SHALL chain-walk multiple subtypes in
  one packet
- `microsoft_cdp` — Microsoft CDP (subtype 0x01 device beacon) +
  Swift Pair (0x03/0x05/0x06/0x08) → device_type / version / flags /
  salt / device_hash; Swift Pair extracts the UTF-8 model name
- `ruuvi` — RuuviTag Format 5 (cid 0x0499 + format byte 0x05) →
  temperature, humidity, pressure, accel, battery, tx_power,
  movement, seq, MAC

These five MUST stay registered and discoverable; removing one MUST
go through a REMOVED Requirement on this capability.

#### Scenario: iBeacon broadcast
- **WHEN** an iBeacon advertises UUID 550e8400-..., major 1, minor 42, tx_power -59
- **THEN** decode_all returns `{ibeacon.uuid: "550e8400-...", ibeacon.major: 1, ibeacon.minor: 42, ibeacon.tx_power: -59}`

#### Scenario: Xiaomi MiBeacon temperature broadcast
- **WHEN** a Mi Smart Sensor broadcasts `service_data={"FE95": "..."}`
- **THEN** the bundled decoders abstain (Xiaomi MiBeacon decoding is not in scope; this is an explicit gap, not a regression). Vendor still resolves to Xiaomi via the lookup chain.

### Requirement: Decoders SHALL NOT claim semantics for bits where public docs disagree
Decoders SHALL surface raw status / flag bytes verbatim with mechanical
labels (`status_hex`, `flags`, etc.) and SHALL NOT claim "bit X = locked"
or similar version-fragile interpretations. Apple Continuity and
Microsoft CDP have several status bytes where community
reverse-engineering writeups disagree on bit semantics, and Apple / MS
change them between iOS / Windows major versions.

#### Scenario: Apple Nearby Info status byte
- **WHEN** an iPhone advertises status byte `0x36`
- **THEN** the decoder emits `nearby_info.status_hex="0x36"`, `nearby_info.action_code_hi=3`, `nearby_info.flags_lo=6` — but does NOT emit `nearby_info.locked=False` or similar interpretation

### Requirement: Decoders SHALL run only when the relevant identifying bytes match
A decoder SHALL gate on the appropriate identifier(s) before
processing: vendor cid for manufacturer-data decoders, service UUID
for service-data decoders, frame-type byte for Eddystone-style
multi-frame protocols. SHALL NOT shotgun-decode every device.

#### Scenario: iBeacon decoder on non-Apple cid
- **WHEN** a Microsoft cid (6) advertisement happens to have bytes shaped like `0215...`
- **THEN** the iBeacon decoder skips (cid != 0x004C), so the modal does not surface a fake iBeacon UUID

#### Scenario: Eddystone decoder on non-FEAA service-data
- **WHEN** a device emits `service_data={"FE95": "..."}` (Xiaomi)
- **THEN** the Eddystone decoder skips (UUID != FEAA)

### Requirement: A generic recogniser SHALL surface manufacturer data for vendors without a dedicated decoder
The decoder package SHALL ship a `manufacturer` decoder that runs for any
device carrying a company-id NOT owned by one of the dedicated decoders
(Apple / Microsoft / Xiaomi-Huami / Ruuvi). It SHALL emit `mfg.cid` (the
company-id), `mfg.vendor` (the resolved vendor name, when known),
`mfg.body_hex` (the bytes after the company-id prefix), and `mfg.body_len`.
It SHALL abstain on a missing, invalid, or company-id-only (no body)
manufacturer payload, and SHALL NOT assign a `device_type` or `device_class`
from the company-id — a chip- or module-vendor id does not identify a product,
so that would be a fabricated semantic claim.

#### Scenario: Long-tail vendor advert is surfaced, not blank
- **WHEN** a device advertises manufacturer data under a company-id with no dedicated decoder (e.g. Polar / Telink / Honor)
- **THEN** `decode_all` returns `mfg.cid` + `mfg.body_hex` (+ `mfg.vendor` when resolved), and emits no `device_type` / `device_class`

#### Scenario: Dedicated-decoder vendors are not double-emitted
- **WHEN** the company-id belongs to a dedicated decoder (Apple / Microsoft / Xiaomi-Huami / Ruuvi)
- **THEN** the generic recogniser abstains, leaving only that decoder's protocol-namespaced fields

### Requirement: Golden cross-language BLE decoder vectors
The BLE decoder suite SHALL validate its runtime `decode_all()` and `detect_advertisement()` outputs against the committed `ble-decoder-fixtures.json` golden vectors covering iBeacon, Eddystone (UID/URL/TLM/EID), Apple Continuity (Nearby Info, Find My, Handoff), Microsoft CDP, Ruuvi Format 5, Xiaomi/Huami, generic manufacturer fallback, SmartTag, and Tile.

#### Scenario: Decoder regression is caught by golden fixture check
- **WHEN** `tests/test_decoders.py::test_golden_ble_decoder_fixtures_match_runtime` runs
- **THEN** every vector's decoded dictionary and `(type, device_class)` tuple matches the committed fixture exactly

### Requirement: Built-in BLE decoders SHALL cover Apple Proximity Pairing, Xiaomi MiBeacon, Google Fast Pair, BTHome v2, and Matter commissioning
Built-in decoders registered in `diting.decoders` SHALL decode:
- Apple Continuity `0x07` Proximity Pairing (`apple_proximity.*`: model name from 16-bit model ID, left/right/case battery percentages when valid, charging/lid flags)
- Xiaomi MiBeacon `FE95` service data (`mibeacon.*`: product ID, mapped model name when known, encrypted flag, frame counter, embedded MAC when present)
- Google Fast Pair `FE2C` service data (`fast_pair.*`: discoverable 24-bit model ID + mapped model name or account-key filter mode)
- BTHome v2 `FCD2` service data (`bthome.*`: version, encrypted flag, trigger flag, and unencrypted battery/temperature/humidity values)
- Matter commissioning `FFF6` service data (`matter.*`: opcode, 12-bit discriminator, vendor ID, product ID)

All decoders SHALL abstain (`return None`) without raising on malformed or truncated payloads.

#### Scenario: AirPods Pro 2 Proximity Pairing frame
- **WHEN** an Apple `0x004C` advertisement contains Continuity type `0x07` with model ID `0x1420`
- **THEN** `decode_all()` emits `apple_proximity.model == "AirPods Pro 2"` and `detect_advertisement()` returns `type == "AirPods Pro 2"`

#### Scenario: Xiaomi MiBeacon thermometer frame
- **WHEN** `service_data` contains UUID `FE95` with product ID `0x055B` (`LYWSD03MMC`)
- **THEN** `decode_all()` emits `mibeacon.product_id == "0x055b"` and `mibeacon.model == "Mijia Thermometer 2 (LYWSD03MMC)"`

### Requirement: Single-battery Apple Proximity models and Xiaomi `0xFCC0` service data SHALL decode accurately

The Apple Continuity Proximity Pairing (`0x07`) decoder SHALL emit single-battery telemetry for over-ear/neckband single-battery models rather than fabricating zero right/case percentages, and the Xiaomi decoder SHALL extract validated UTF-8 device names from `0xFCC0` service data.

#### Scenario: AirPods Max Proximity Pairing emits single battery percentage
- **WHEN** `decode_proximity_pairing` receives an Apple Continuity `0x07` frame for a single-battery model (e.g. `0x0A20` AirPods Max)
- **THEN** it emits `apple_proximity.battery_pct` and does not emit bogus `battery_right_pct: 0` or `battery_case_pct: 0`

#### Scenario: Xiaomi `0xFCC0` service data surfaces embedded device name
- **WHEN** a BLE device carries Xiaomi `0xFCC0` service data containing a valid UTF-8 device name (e.g. `Xiaomi 15`)
- **THEN** the Xiaomi decoder emits `xiaomi.device_name` and BLE device resolution uses it when no local name is advertised

### Requirement: Decoder fidelity and input sanitization
BLE decoders SHALL normalize 128-bit `FCC0` UUIDs in `xiaomi`, abstain on encrypted Eddystone eTLM (`version != 0x00`) and omit the `0x8000` temperature sentinel, sanitize `swift_pair.model` against control characters, and parse extended standard BTHome v2 object IDs (`0x04` pressure, `0x05` illuminance, etc.).

#### Scenario: Encrypted Eddystone eTLM frame
- **WHEN** an `FEAA` TLM frame carries version `0x01`
- **THEN** `eddystone.decode` returns `None` instead of emitting garbage battery or temperature fields.

### Requirement: Expanded BTHome v2, MiBeacon, Google FMDN, Huawei, and Apple Continuity decoding
The BLE decoder registry SHALL:
- Support full BTHome v2 binary sensor and environmental object IDs (`0x00`–`0x54`) so trailing readings in Shelly BLU and BTHome v2 frames are not silently truncated.
- Decode plaintext MiBeacon (`FE95`) object payloads (temperature, humidity, battery, illuminance, moisture, motion, door) when object bytes are present beyond the header and the frame is unencrypted.
- Decode Google Find My Device Network (`FEAA` frame `0x40`/`0x41`) frames in `eddystone.py`.
- Decode Huawei manufacturer frames (`cid 0x027D`) alongside `FDEE` service data in `huawei.py`.
- Walk Continuity TLVs in `ibeacon.py` so iBeacon subframes inside compound Apple frames decode cleanly.
- Decode Apple Continuity `0x06` (HomeKit) and `0x09` (AirPlay Target) subframes in `apple_continuity.py` and recognize Powerbeats Pro 2 (`0x1D20`) and Beats Solo Buds (`0x2820`).
- Preserve 100% conformance with all committed `ble-decoder-fixtures.json` golden vectors.

#### Scenario: BTHome v2 frame with binary sensor before temperature decodes all fields
- **WHEN** `decode_all()` inspects an unencrypted BTHome v2 `FCD2` payload containing a door/occupancy/battery-low object followed by a temperature object
- **THEN** both the binary sensor field and `bthome.temperature_c` are emitted without truncation

#### Scenario: Google FMDN frame on FEAA decodes tracker metadata
- **WHEN** `decode_all()` inspects a `FEAA` service-data payload beginning with `0x40` or `0x41`
- **THEN** `eddystone.frame == "FMDN"` is emitted and `detect_advertisement()` classifies it as `"Google Find My tracker"`

### Requirement: BTHome v2 0x56/0x5E and MiBeacon 0x1017/0x000F SHALL decode with spec-accurate field widths and semantics
BTHome v2 object `0x56` (conductivity) and `0x5E` (direction) SHALL consume 2 bytes (`uint16`). MiBeacon `0x1017` (`uint32` idle seconds without motion) SHALL decode `mibeacon.no_motion_s` and `mibeacon.motion = (idle_s == 0)`. MiBeacon `0x000F` (motion with `uint24` lux) SHALL decode `mibeacon.motion = True` and `mibeacon.illuminance_lux`.

#### Scenario: BTHome direction + battery and MiBeacon dark-room motion decode accurately
- **WHEN** decoding BTHome `405e50460164` or MiBeacon `0x000F` at 0 lux / `0x1017` at 120 s idle
- **THEN** BTHome returns `direction_deg=180.0` and `battery_pct=100`; MiBeacon `0x000F` returns `motion=True, illuminance_lux=0` and `0x1017` returns `no_motion_s=120, motion=False`

### Requirement: MiBeacon `0x1019` door/window decoder SHALL treat timeout-left-open (`0x02`) as open
`mibeacon.py` SHALL decode object `0x1019` byte values `0x00` (open) and `0x02` (not closed after timeout) as `mibeacon.door_open = True` (setting `mibeacon.door_timeout = True` for `0x02`), `0x01` as `mibeacon.door_open = False`, and ignore unknown byte values.

#### Scenario: MiBeacon 0x1019 timeout-open state decodes as open
- **WHEN** a MiBeacon frame carries object `0x1019` with value `0x02`
- **THEN** the decoder emits `mibeacon.door_open = True` and `mibeacon.door_timeout = True`
