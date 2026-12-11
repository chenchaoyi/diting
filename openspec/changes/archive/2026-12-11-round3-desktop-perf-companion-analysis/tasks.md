# Tasks: Round 3 Desktop LAN Sweep Performance, Helper, Companion/Relay & Analysis Hardening

- [x] Optimize `LANInventoryPoller` sweep latency (`-i 0.01`, overlapped SSDP/mDNS, bounded deduplicated rDNS, `run_daemon` offload, scaled `ssdp_timeout_s` in `camera_checkup.py`).
- [x] Harden Swift helper (`Disclaim.swift`, `CameraCommands.swift`, `WiFiScan.swift`, `WiFiAssociate.swift`, `StatusAndNotify.swift`) and verify `swift build`.
- [x] Harden Companion (`camera.py`, `relay_client.py`, `ws_client.py`, `sink.py`, `runtime.py`, `lan_bridge.py`) and Relay (`index.js`, `channel_hub.js`, `apns.js`).
- [x] Harden `InsightEngine`, `ThreatEngine`, `_finalize_daily_trend`, and `i18n._ZH`.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` and add regression tests in `tests/test_round3_perf_companion_analysis.py` and `relay/test/relay.test.js`.
- [x] Pass full local CI gate (`make check`) and verify live `checkup --lang zh --duration 6` completes without LAN sweep timeout.
