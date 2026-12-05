# Proposal: Cross-repo protocol sync, shared BLE golden fixtures, and payload-equality display merge

## Why
Desktop `diting` and sibling `diting-mobile` share the `companion-protocol` contract, SIG/OUI lookup tables, and BLE payload decoders, but previously relied on manual copy-paste and had no shared BLE decoder golden vectors — allowing subtle cross-language divergence (such as inverted Apple Continuity nibbles) and diverging rotation-merge rules (`diting-mobile`'s `mergeForDisplay` already fused non-Apple identical manufacturer payloads across RSSI drift while desktop `merge_for_display` did not).

## What Changes
- Emit `fixtures/ble-decoder-fixtures.json` from `diting.companion.protocol._generate` (hash-pinned in `manifest.json`), containing canonical BLE advertisement vectors and expected outputs from `decode_all()` and `detect_advertisement()` across iBeacon, Eddystone (UID/URL/TLM/EID), Apple Continuity (Nearby Info, Find My, Handoff), Microsoft CDP, Ruuvi Format 5, Xiaomi/Huami, generic manufacturer fallback, SmartTag, and Tile.
- Add `scripts/sync_protocol.py` to regenerate protocol artifacts, sync `protocol/` and shared BLE/OUI JSON tables into sibling `../diting-mobile`, support `--check` drift verification, and optionally invoke mobile `conformance_test.dart`.
- Back-port `diting-mobile`'s non-Apple payload-equality rotation fusion into desktop `ble.py:merge_for_display()` so identical non-trivial non-Apple manufacturer payloads collapse across RSSI drift (bounded by `_PAYLOAD_FUSE_MAX_ACTIVE`).

## Impact
- `src/diting/companion/protocol/_generate.py`, `manifest.json`, `fixtures/ble-decoder-fixtures.json`
- `scripts/sync_protocol.py`
- `src/diting/ble.py`
- `DEVELOPMENT.md`, `docs/zh/DEVELOPMENT.md`, `tests/TESTING.md`, `docs/zh/TESTING.md`
