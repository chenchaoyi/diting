# Tasks

- [x] 1. Propose OpenSpec delta specs for `companion-bridge` and `remote-camera`
- [x] 2. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with PR 1D test coverage
- [x] 3. Harden `relay/` (body limits, APNs token validation + stale cleanup, `"insight"` category, idempotent push dedupe, atomic drain, latest-frame `/media` + 30s TTL, `/command` conflict/expiry handling, Cron cleanup) + update `relay/test/relay.test.js`
- [x] 4. Harden desktop companion (`DITING_COMPANION_PUSH_PRIVACY`, `RelayClient` locking + 4xx poison-pill drop + `delete_channel()`, CLI/TUI unpair/re-pair relay cleanup)
- [x] 5. Harden remote-camera lifecycle (`CamStream` process-group teardown, `CameraSessionDriver` locking + `stop()` + clamped `camera.start.args` + `camera_session` audit events + live `camera_enabled` watch + TUI/headless full-path shutdown)
- [x] 6. Update `SECURITY.md`, `README.md`, `docs/zh/README.md`, `src/diting/i18n.py` (EN+ZH parity), and run full `make check` + mutation sanity verification
