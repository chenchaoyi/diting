# Tasks: Calibrate Health Scoring, Instant Daemon Cold-Start, Menu Bar Concurrency & Checkup Precision

## 1. Canonical Test Plan & OpenSpec Setup

- [x] 1.1 Document all new Python (`tests/test_round1_scoring_daemon_checkup.py`) and Swift (`DitingMenuBarTests`) regression & class-wide guard cases in `tests/TESTING.md` and `docs/zh/TESTING.md`

## 2. 7-Day Health Scoring, Outage Accuracy & Familiarity Schema

- [x] 2.1 Fix macOS BSD `/sbin/ping` & `/sbin/ping6` flags and discard scheduler-inflated `_tcp_probe_once` timings (`> 1.25x timeout`) while preserving reachability in `src/diting/latency.py`
- [x] 2.2 Add topological WAN-healthy router CoPP suppression and injectable-clock sleep/suspend reset + `12s` post-wake grace in `src/diting/outage_log.py`, `src/diting/capture.py`, and `src/diting/tui/app.py`
- [x] 2.3 Upgrade `render_launchd_plist` to `"ProcessType": "Standard"` + `"AssociatedBundleIdentifiers": ["dev.ccy.diting.desktop"]`, acquire `daemon.lock` + write `"warming_up": True` status before heavy imports/scene resolution, reuse one `MacOSWiFiBackend`, raise `start_daemon(wait_s=20.0)` with fast-fail `proc.poll()`, and add readiness polling to `install_launch_agent`
- [x] 2.4 Calibrate `src/diting/weekly_report.py` (duration-weighted outages normalized per monitored day, non-double-counted overlapping `loss_burst` events, daily-rate `latency_spike` scaling, observed-span `daily_scores`, `A`–`F` grades) and support both flat `FamiliarityStore.flush()` dicts and `"records"` wrappers

## 3. Menu Bar Concurrency, Cancelable Checkup, `daemon.flock` & ZH Honesty

- [x] 3.1 Update `MenuBarController.swift` with concurrent `runDitingCapture`, `DispatchGroup` dual-pipe draining, `35s` process watchdog, cancelable `activeCheckupProcess` (`Cancel` / `xmark`), `daemon.flock` non-blocking liveness probe, `0o700` `DirectoryFileWatcher` directory creation, and localized ZH error fallbacks
- [x] 3.2 Update `MenuBarPopoverView.swift` with honest parenthesised italic empty copy when `weekly == nil`, top 1–2 `topUnconfirmed` lingering devices preview, `dotStateForSnapshot`-unified header status dot, ZH localization of structured checkup finding reasons, and `220 pt`-capped `ScrollView` findings container

## 4. Checkup False-Positive Elimination, Companion Latency/I/O & Surface Polish

- [x] 4.1 Wire `BonjourPoller` in `camera_checkup._collect_lan_hosts()`, exclude AirPlay/RAOP RTSP banners (`AirTunes`/`AirPlay`/`Shairport`) and port-554-only classified non-camera hosts, and tighten `"tapo"` to `("tapo c", "tapo-c")`
- [x] 4.2 Include RTT readiness & weekly grade in `DesktopStatusThrottle`, batch `.seq` persistence once per `CompanionSink.flush()` instead of per-event `fsync()`, and pass active `ble_devices` (`[]` when quiet) in `_run_remote_checkup`
- [x] 4.3 Sweep remaining user-facing `diting-tianer.app` strings to `diting.app` (EN + ZH `i18n.py` parity), update `companion status` + `HelpScreen` + off-UI-thread `WeeklyReportScreen`, add `daemon-events.jsonl` fallback to `analyze` & `troubleshoot`, add `launchctl: "dev.ccy.diting.daemon"` + Homebrew upgrade service restore, align `release.yml` to `macos-14` (verified with `actionlint`), and pass mutation sanity + full `make check`
