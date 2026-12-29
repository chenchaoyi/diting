# Tasks: BLE recognition, multi-packet integrity, and anti-overmerge aggregation

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with new test coverage for BLE multi-packet merging, anti-overmerge clustering, presence gate span check, connected disconnect/reconnect, decoders, familiarity/threats, and BLE TUI/modal improvements.
- [x] Implement BLE multi-packet union/merging, specificity ranking, brand/tracker detections, device-class enrichment, anti-overmerge clustering, sticky cluster representative, presence gate span check, and connected disconnect/reconnect in `src/diting/ble.py`.
- [x] Upgrade BLE decoders (`bthome.py`, `mibeacon.py`, `eddystone.py`, `huawei.py`, `ibeacon.py`, `apple_continuity.py`, `microsoft_cdp.py`) while preserving all 29 `ble-decoder-fixtures.json` golden vectors.
- [x] Harden `src/diting/familiarity.py`, `src/diting/event_log.py`, and `src/diting/threats.py` (static sub-identities, no `stable_id` for `ble:vg:`, separated tracker `follows_you` tracking).
- [x] Fix `BLEDetailScreen` distance estimate, live refresh, `BLEHistory` dedup, diagnostics single-counting, `Closest` EMA consistency, connected ID tail, redundant event vendor prefixes, and BLE `s` sort cycling across `src/diting/tui/` and `src/diting/i18n.py`.
- [x] Add unit and Textual regression tests covering every fix and perform mutation sanity checks.
- [x] Run `make check` and `python3 scripts/openspec_check.py --changes` and verify live office capture improvement.
