# Design: BLE Identification v2

## Honest & Conservative Decoding Policy

Every new decoder and classification follows the repo's "never invent unstable bit semantics" invariant:

1. **Apple Continuity (`0x004C`)**:
   - `0x2720` (wire bytes `27 20`, LE `0x2027`) maps to `"AirPods Pro 3"` in `APPLE_PROXIMITY_MODELS`.
   - TLV `0x1C` maps conservatively to `"Apple Continuity"` in `_APPLE_CONTINUITY_TYPE`.
2. **HPE Aruba (`0x011B`)** (`src/diting/decoders/aruba.py`):
   - Parses company ID `0x011B` (Aruba Networks / HPE). Subtype `0x08` (`aruba.subtype = "0x08"`, `aruba.frame = "aruba_ap_beacon"`) classifies as `("Aruba AP beacon", "Access Point")`; other `0x011B` frames classify as `("Aruba beacon", "Access Point")` and surface raw `aruba.body_hex` / `aruba.body_len`.
3. **Huawei Nearby (`0xFDEE`)** (`src/diting/decoders/huawei.py`):
   - Decodes `service_data["FDEE"]` (Bluetooth SIG Member UUID assigned to Huawei Technologies Co., Ltd.). Surfaces `huawei.service_uuid`, `huawei.header_hex` (first 3 bytes when present), `huawei.payload_hex`, and `huawei.payload_len` without fabricating unverified battery offsets. `detect_advertisement()` classifies `"FDEE"` as `("Huawei Nearby", None)`.
4. **Samsung Continuity (`0x0075`)** (`src/diting/decoders/samsung.py`):
   - Parses `cid == 0x0075`. Surfaces `samsung.cid`, `samsung.frame_type` (`0x42` → `"continuity"` else hex), `samsung.body_hex`, and `samsung.body_len`. In `detect_advertisement()`, `SmartTag` (`FD5A`) retains highest priority; non-SmartTag `0x0075` with frame type `0x42` classifies as `("Samsung Continuity", None)`.
5. **Single-Category Ecosystem Service / CID Rules** in `detect_advertisement()`:
   - Huami / Amazfit / Zepp `5A310100/0200/0300` → `("Amazfit / Zepp", "Wearable")`
   - Xiaomi HyperOS `FCC0` / `FDAA` / `FD2D` → `("Xiaomi HyperOS", None)`
   - Sony `0x012D` / `FD2A` / `96CC203E506846AD9F56F11C86A42E4C` → `("Sony audio", "Audio")`
   - Bose `FEBE` / `FDD2` → `("Bose audio", "Audio")`
   - Marshall `0x065A` / `FCCD` → `("Marshall audio", "Audio")`
   - Sennheiser `FDCE` → `("Sennheiser audio", "Audio")`
   - Garmin `0x0087` → `("Garmin wearable", "Wearable")`
   - OPPO `0x079A` → `("OPPO Nearby", None)`
6. **All-letter Base64 Ephemeral Token Heuristic**:
   - Extends `is_ephemeral_token_name()` so 20–32 char purely alphabetic mixed-case strings with `>= 6` upper↔lower transitions (and no brand pattern hit) are recognized as rotating Base64 app tokens (`NGMeaxtVLKxpmRUpUWHEVroTw`), while normal CamelCase identifiers (`MyMacBookProOffice` has 5 transitions and hits brand/word structure) remain untouched.
7. **Cross-Repo Protocol Conformance**:
   - Add golden vectors for all new decoders and classifications to `src/diting/companion/protocol/_generate.py` and run `python -m diting.companion.protocol._generate` to update `ble-decoder-fixtures.json` and `manifest.json`.
