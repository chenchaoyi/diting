# Tasks: Round 5 Clean-Room Convergence Fixes (Wave 9)

- [x] Classify Apple Find My `0x12` status-byte device kind `3` (AirPods) as `AirPods`/`Audio` in `src/diting/ble.py` and guard Apple tracker signature matching against non-tracker Apple/AirPods frames in `src/diting/camera_checkup.py`.
- [x] Guard `_departed_identifiers` expiry for active devices in `src/diting/ble.py` so devices returning inside the 600 s cooldown never emit back-dated `BLEDeviceSeenEvent`.
- [x] Replace in-place `self._history["wan"].clear()` with `self._history["wan"] = deque()` in `src/diting/latency.py`.
- [x] Wire `self._threat_engine.observe_active_ble()` on `network_change` in `src/diting/capture.py`.
- [x] Handle corrupt `diting-companion.json` cleanly (exit 1 + `--json` error) in `_companion_status()` and `_companion_camera()` in `src/diting/cli/companion_cmd.py` with ZH translation in `src/diting/i18n.py`.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add `tests/test_round5_convergence_wave9.py`, run mutation sanity check + `make check`, and re-verify convergence.
