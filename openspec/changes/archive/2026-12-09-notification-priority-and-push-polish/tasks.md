# Tasks

- [x] Forward `push.critical = True` from `CompanionSink` / `RelayClient` only for `insight` events with `severity == "critical"`.
- [x] Update `relay/src/apns.js` so `interruption-level: "time-sensitive"` is set only when `opts.critical` is true (non-critical insights use `"active"`).
- [x] Update `tests/TESTING.md`, `docs/zh/TESTING.md`, Python companion tests, and `relay/test/relay.test.js`.
- [x] Run full local `make check` gate (`ruff`, `pytest` EN+ZH, `relay npm test`, `tui_snapshot --check`, `check-design.sh`).
