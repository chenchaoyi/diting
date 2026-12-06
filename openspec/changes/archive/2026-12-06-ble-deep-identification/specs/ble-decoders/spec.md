## ADDED Requirements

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
