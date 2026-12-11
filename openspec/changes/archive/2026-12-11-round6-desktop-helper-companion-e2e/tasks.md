## 1. Helper LaunchServices & Camera TCC Fixes
- [x] Propagate real non-zero exit codes from JSON in `WiFiAssociate.swift` & `WiFiScan.swift`, and check JSON `code`/`error` in `_helper.py`
- [x] Run `camsnap` in a process group with `killpg` on timeout and pass `timeout=38.0` from `enable_camera()`

## 2. Companion E2E & Checkup Fixes
- [x] Clean up `CamStream`/`CameraSessionDriver` on helper error JSON or premature EOF
- [x] Guard `drain_commands()`/`poll_commands()` and detach companion sink/timers in `DitingApp` on unpair or HTTP 403 revocation
- [x] Propagate `scan_with_error()` failures in `camera_checkup._collect_wifi_aps()` and add Round 6 regression tests
