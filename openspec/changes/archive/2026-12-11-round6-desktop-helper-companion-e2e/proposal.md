# Proposal: Round 6 Desktop Helper, Companion E2E & Checkup Hardening

## Why
Round 6 adversarial convergence audit uncovered 5 concrete end-to-end defects: LaunchServices `open -W` always returning exit 0 (breaking `associate` error codes and swallowing `scan`/`connection` errors), `CamStream`/`CameraSessionDriver` wedging on premature helper EOF, interactive `DitingApp` polling revoked/unpaired companion channels indefinitely, `enable_camera()` 8s timeout fighting Swift's 30s Camera TCC prompt, and `camera_checkup._collect_wifi_aps()` dropping Wi-Fi scan errors.

## What Changes
- Derive real non-zero exit codes from inner JSON payloads in `WiFiAssociate.swift` and `WiFiScan.swift`, and check JSON `code`/`error` fields directly in `src/diting/_helper.py`.
- Launch `camsnap` in its own process group (`start_new_session=True`) with `killpg` cleanup on timeout, and pass `timeout=38.0` from `runtime.enable_camera()`.
- Raise `RuntimeError` from `CamStream.frames()` on helper error JSON or unexpected subprocess exit, and clean up `CameraSessionDriver._run_pump()` on 0-frame premature EOF.
- Guard `CompanionSink.drain_commands()` and `RelayClient.poll_commands()` on `_unpaired`/`_closed`/`_auth_rejected`, and detach the companion sink/timers in `DitingApp` when unpaired or HTTP 403 revoked.
- Switch `camera_checkup._collect_wifi_aps()` to `_helper.scan_with_error()` so scan failures surface in `report.errors`.

## Impact
- Restores accurate macOS Wi-Fi associate/scan error reporting, eliminates zombie camera helper processes and premature TCC prompt kills, and stops interactive TUI background polling immediately on unpair/revocation.
