# Delta for ble-decoders

## ADDED Requirements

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
