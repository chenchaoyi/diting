# Tasks

- [x] 1. Implement `src/diting/daemon.py` (`launchd` plist generation/control, PID-verified `daemon.lock`, atomic `daemon-status.json`, continuous daemon runner) and `src/diting/cli/daemon_cmd.py` (`install`, `uninstall`, `start`, `stop`, `restart`, `status`, `logs`, `run` with `--json`).
- [x] 2. Enhance `CaptureEngine` with optional status/telemetry callbacks (`OutageTracker`, `LanSnapshotThrottle`, `desktop_status` heartbeat, full v4 control command handler) and add `daemon.lock` coexistence auto-mute + `daemon: active` subtitle chip in `DitingApp`.
- [x] 3. Upgrade `helper/` to build `diting.app` (`diting-app`, `dev.ccy.diting.desktop`, localized `diting` / `谛听` display names, `MenuBarController.swift`, `--setup` support, optional `DITING_CODESIGN_IDENTITY`).
- [x] 4. Update `_helper.py`, `permission.py`, `install.sh`, `scripts/package_release.sh`, `.github/workflows/release.yml`, and `Makefile` for `diting.app` with seamless legacy `diting-tianer.app` fallback.
- [x] 5. Update EN + ZH `i18n.py`, `README.md` / `docs/zh/README.md`, `tests/TESTING.md` / `docs/zh/TESTING.md`, add comprehensive daemon/coexistence/helper/menubar tests (with mutation sanity), build `make helper`, run `make check`, and archive this OpenSpec change.
