# Tasks: ci-release-and-runtime-reliability

- [x] Optimize `.github/workflows/release.yml`, `.github/workflows/test.yml`, and `install.sh` download timeout & step reporting.
- [x] Fix CLI safety and contract bugs in `companion_cmd.py`, `sessions.py`, `setup_cmd.py`, `capture_cmd.py`, `replay_cmd.py`, `troubleshoot_cmd.py`, and `sensors_cmd.py`.
- [x] Harden `event_log.py`, `poller.py`, `macos_backend.py`, `_helper.py`, `ble.py`, `_watchdog.py`, `threats.py`, `capture.py`, `environment.py`, `familiarity.py`, `lan.py`, `lan_probes.py`, `latency.py`, and `mdns.py`.
- [x] Harden `companion/{sink,runtime,camera,ws_client}.py` and `relay/src/index.js` + `relay/migrations/0005_revoked_channels.sql` + `relay/test/relay.test.js`.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` first, add unit/regression tests covering every fix, archive `ci-release-and-runtime-reliability`, and pass full `make check`.
