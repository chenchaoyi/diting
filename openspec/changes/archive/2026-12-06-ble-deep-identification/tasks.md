# Tasks: ble-deep-identification

- [x] Extend `scripts/update_vendors.py` and `scripts/sync_protocol.py` for official Bluetooth SIG `bluetooth_appearances.json` and refresh all four SIG tables
- [x] Expand `src/diting/ble.py` with `load_appearances()`, expanded `_LONG_MEMBER_UUIDS`, `_NAME_PATTERN_VENDORS`, Apple AirPods/Beats model detection, and standard GATT / ecosystem type detection in `detect_advertisement()`
- [x] Upgrade `src/diting/decoders/apple_continuity.py` (`0x07` Proximity Pairing model + battery) and add `mibeacon.py`, `fast_pair.py`, `bthome.py`, and `matter.py` decoders registered in `src/diting/decoders/__init__.py`
- [x] Update `src/diting/companion/protocol/_generate.py` with golden vectors for all new BLE decoders and regenerate `protocol/` fixtures + `manifest.json`
- [x] Update `tests/TESTING.md` & `docs/zh/TESTING.md`, add unit tests for all new decoders/tables/classifiers, and pass `make check`
