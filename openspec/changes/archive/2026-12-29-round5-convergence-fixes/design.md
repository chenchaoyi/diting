# Design: Round 5 Clean-Room Convergence Fixes (Wave 9)

## Key Decisions

1. **Dual-layer AirPods `0x12` protection**:
   - In `ble.detect_advertisement()`, inspect `(mfg_bytes[start] >> 4) & 0x03` when `st == 0x12`: device kind `3` maps to `primary_type = "AirPods"` and `found_dc = "Audio"` instead of `fallback_find_my = "AirTag"`, keeping `0/1/2` (offline Apple device, AirTag, 3rd-party Find My accessory) unchanged.
   - In `camera_checkup.assess_ble_surveillance()`, compute `_is_apple_find_my_airpods(mhex)` upfront and guard the `"airtag"`/`"find my tracker"` branch against `is_non_tracker_apple`, while leaving non-Apple trackers (`smarttag`, `tile`, `chipolo`, `fmdn`) unaffected.
2. **Thread-safe WAN history reset**:
   - Rebinding `self._history["wan"] = deque()` replaces the reference atomically so an in-progress `aggregate("wan")` iterating the prior `deque` never raises `RuntimeError: deque mutated during iteration`.
3. **Cooldown expiry without back-dated seen timestamps**:
   - In `BLEPoller._detect_transitions()`, an entry in `_departed_identifiers` that is currently present in `_devices` is expired only if `(active.first_seen - left_at).total_seconds() >= 600.0`, preventing a device that flapped back inside the cooldown from later emitting a 10-minute-old `BLEDeviceSeenEvent`.
4. **Headless `CaptureEngine` `observe_active_ble` parity**:
   - Mirrors `DitingApp._fire_network_change()` so `diting stream` and `diting capture` detect continuously carried trackers across location changes identically to the TUI.
5. **Corrupt companion state handling in `status`/`camera`**:
   - `_load_state_or_exit(cstate, json_mode=...)` catches `(OSError, ValueError, KeyError, TypeError, AttributeError)` and emits a clean CLI/JSON error (exit 1) pointing the user to `diting companion pair` / `unpair`.
