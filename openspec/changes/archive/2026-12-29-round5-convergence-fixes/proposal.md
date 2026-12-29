# Proposal: Round 5 Clean-Room Convergence Fixes (Wave 9)

## Why

Clean-room adversarial verification of `v2.3.5..HEAD` caught 1 P1 and 4 P2 issues:

1. **P1 — End-to-end AirPods `0x12` Find My false positive through `ble.py` → `camera_checkup.py`**: `ble.detect_advertisement()` classified unnamed Apple `0x12` beacons with status-byte device kind `3` (AirPods, `4c00121930...`) as `type="AirTag"`, causing `assess_ble_surveillance()` to fire a HIGH tracker alert before reaching `_is_apple_find_my_separated()` (even after a later SCAN_RSP added the AirPods name).
2. **P2 — Cross-thread `deque.clear()` race in `LatencyPoller`**: `_resolve_and_update_wan()` mutated `self._history["wan"]` via `.clear()` on the daemon worker thread while `aggregate("wan")` iterated it on the event-loop thread.
3. **P2 — Back-dated `BLEDeviceSeenEvent` when a static-UUID device returns within the 600 s cooldown**: Expiring `_departed_identifiers` while `ident` was already active with `first_seen - left_at < 600s` re-graduated it with an old `first_seen` timestamp.
4. **P2 — Headless `CaptureEngine` missed `ThreatEngine.observe_active_ble()` on `network_change`**: Continuously carried trackers only updated across epochs in the TUI, not in `diting stream` / `capture`.
5. **P2 — Corrupt `diting-companion.json` tracebacks in `companion status` / `companion camera`**: Only `pair` and `unpair` handled malformed companion state cleanly.

## What Changes

- **`src/diting/ble.py` + `src/diting/camera_checkup.py`**: Classify Apple `0x12` status-byte device kind `3` as `AirPods` / `Audio` (never `AirTag`), guard `assess_ble_surveillance()`'s Apple tracker branch against `is_non_tracker_apple` and AirPods `0x12` status frames, and ensure `_detect_transitions()` only expires an active `_departed_identifiers` entry when `active.first_seen - left_at >= 600s`.
- **`src/diting/latency.py`**: Replace `self._history["wan"] = deque()` instead of in-place `.clear()` when WAN IP changes so concurrent `aggregate("wan")` iteration is thread-safe.
- **`src/diting/capture.py`**: Track `self._latest_ble` in `_ble_consumer` and feed active BLE payloads to `self._threat_engine.observe_active_ble()` inside `_fire_network_change()`.
- **`src/diting/cli/companion_cmd.py` + `src/diting/i18n.py`**: Handle corrupt `diting-companion.json` cleanly in `_companion_status()` and `_companion_camera()` (exit 1 with structured error under `--json`).

## Impact

- Affected specs: `bluetooth-scanning`, `link-health`, `threats`, `companion-bridge`.
