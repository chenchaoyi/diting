# Design: `diting daemon` & Unified `diting.app` Menu Bar

## 1. `diting daemon` Architecture (`src/diting/daemon.py`)

- **Paths** (rooted at `sessions.state_dir()`, default `~/.diting`, mode `0700`):
  - Lockfile: `daemon.lock` (`0600` JSON `{pid, pid_start_time, started_at, scene, version}`). Liveness requires `pid > 0`, `os.kill(pid, 0)` succeeding, not a zombie, and matching `ps -o lstart=` `pid_start_time`.
  - Status snapshot: `daemon-status.json` (`0600`, written atomically every 5s and marked `"running": false` on clean exit).
  - Logs: `logs/daemon.out.log` and `logs/daemon.err.log`.
  - LaunchAgent plist: `~/Library/LaunchAgents/dev.ccy.diting.daemon.plist` (overridable via `DITING_LAUNCH_AGENTS_DIR` for hermetic tests).
- **Coexistence with TUI**:
  - `is_daemon_running()` returns `(True, lock_dict)` iff a live process *other than `os.getpid()`* holds a valid `daemon.lock`.
  - `DitingApp` checks `is_daemon_running()` at startup (and on companion state refresh): when True, it sets `self._daemon_active = True`, skips instantiating `CompanionSink` / `CameraSessionDriver`, and displays `daemon: active` (`守护进程：运行中`) in the TUI subtitle.

## 2. Unified `diting.app` Menu Bar (`helper/`)

- **Single Bundle, Dual Role**:
  - `helper/diting.app` (`CFBundleIdentifier = dev.ccy.diting.desktop`, `CFBundleExecutable = diting-app`, `LSUIElement = true`).
  - Short-lived CLI invocations (`diting-app scan`, `ble-scan`, `camstream`, `location-status`, …) execute immediately in `main.swift` and exit with zero single-instance check.
  - GUI launch (no subcommand):
    - Single-instance check via `NSRunningApplication.runningApplications(withBundleIdentifier:)`: if another GUI instance is running and `--setup` was not requested, exits 0 cleanly; if `--setup` was requested, posts a distributed notification (`dev.ccy.diting.openSetup`) so the running menu bar opens the permission onboarding window, then exits 0.
    - Installs `MenuBarController` (`NSStatusItem` with template icon + localized EN/ZH `NSMenu` refreshed on `menuWillOpen` from `~/.diting/daemon-status.json` — zero background timer drain while closed).
    - Automatically opens the `HelperAppDelegate` TCC permission window if `--setup` is passed OR Location/Bluetooth TCC is `.notDetermined`.
- **Migration & Signing**:
  - `helper/build.sh` signs with `${DITING_CODESIGN_IDENTITY:--}` (Developer ID when configured, ad-hoc `-` by default).
  - `_helper.find_helper()` checks `diting.app` before legacy `diting-tianer.app` at every search tier (`helper/`, `/Applications`, `~/Applications`, `~/Library/Application Support/diting/`).
  - `install.sh` stops any running `diting-app` / `diting-tianer` GUI instance, removes legacy `diting-tianer.app`, and installs `diting.app`.
