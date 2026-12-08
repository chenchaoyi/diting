# Tasks

- [x] Add OpenSpec proposal, design, delta spec, and tasks under `openspec/changes/ble-identification-v2/`
- [x] Add `aruba.py`, `huawei.py`, and `samsung.py` decoders, register them in `decoders/__init__.py`, and update `manufacturer.py` `_DEDICATED_CIDS`
- [x] Update `apple_continuity.py` (`0x2720` AirPods Pro 3) and `ble.py` (`detect_advertisement`, `is_ephemeral_token_name`, `_NAME_PATTERN_VENDORS`, `_NAME_DEVICE_CLASSES`)
- [x] Add EN↔ZH i18n entries for new device classes in `src/diting/i18n.py`
- [x] Expand `src/diting/companion/protocol/_generate.py` golden vectors and regenerate `ble-decoder-fixtures.json` & `manifest.json`
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, and add unit + mutation-checked tests in `tests/test_ble.py` and `tests/test_decoders.py`
- [x] Validate OpenSpec, archive `ble-identification-v2`, and run full `make check`
