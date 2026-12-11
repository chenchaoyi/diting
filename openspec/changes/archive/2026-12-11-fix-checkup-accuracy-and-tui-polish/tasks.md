# Tasks
- [x] Eliminate BLE tracker false positives (`4c001202` nearby heartbeats, AirPods compound frames, `FE2C` Fast Pair) and add `FEAA` (`0x40`/`0x41`) FMDN detection.
- [x] Detect local Fake-IP TUN proxies in `gateway_audit.py` via dual `.invalid` probing and surface honest status in `checkup_cmd.py` (EN/ZH).
- [x] Fix BLE warm-up diagnostics copy and Bonjour same-host vendor inheritance in `tui/app.py`.
- [x] Add regression tests and update `tests/TESTING.md` + `docs/zh/TESTING.md`.
