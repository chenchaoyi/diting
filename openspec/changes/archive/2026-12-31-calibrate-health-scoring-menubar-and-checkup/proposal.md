# Proposal: Calibrate 7-Day Health Scoring, Instant Daemon Cold-Start, Menu Bar Concurrency & Checkup Precision

## Why

Forensic six-surface auditing of `diting v3.1.1` uncovered five coupled accuracy, latency, and UX defects on live macOS deployments:

1. **5-part 7-Day Health Score & Outage False-Positive Chain (`99.893%` uptime scoring `43/100 [D]`)**:
   - macOS BSD `/sbin/ping` treated `-t 64` as a `64s` timeout rather than TTL (`-m`) and lacked `-n -i 0.1`.
   - Enterprise and home gateways rate-limiting ICMP echoes (CoPP) while routing WAN TCP/53 traffic cleanly were misclassified as `"router"` outages and `loss_burst` alerts.
   - `dev.ccy.diting.daemon.plist` ran under `"ProcessType": "Background"` (Darwin-BG QoS clamp), starving userland threads after kernel TCP `connect()` completed and fabricating multi-second RTT spikes (e.g. `13,687 ms`).
   - `OutageTracker` lacked macOS lid-close sleep / process-suspend detection (`dt_wall - dt_mono > 5s` or inter-sample gap `> 20s`) and post-wake re-association grace (`12s`).
   - `weekly_report._compute_score` charged flat `-3.0` per micro-blip regardless of monitored span, double-penalized `loss_burst` events overlapping recorded `OutageRecord` windows, capped latency spikes too aggressively, and padded unmonitored pre-first-event days into `daily_scores`.
2. **`weekly_report.py` Schema Mismatch Against Real `FamiliarityStore`**:
   - `FamiliarityStore.flush()` persists a flat top-level JSON dictionary `{"lan:...": {...}, "ble:...": {...}}`, whereas `_analyze_familiarity_devices` looked exclusively for `doc.get("records")` and returned all-zero newcomer/unconfirmed counts on real user profiles.
3. **Daemon Cold-Start Lock Delay & Double Helper Spawn**:
   - `diting daemon run` imported heavy modules and invoked `_resolve_scene_at_startup()` (spawning `diting.app --args connection` on a throwaway `MacOSWiFiBackend`) *before* acquiring `daemon.lock` or writing an initial `daemon-status.json`, causing XProtect cold-starts to time out `start_daemon` (`12s`) and delaying Menu Bar `Auto-start: On` status reflection.
4. **Menu Bar Serial CLI Queue, Pipe Deadlock Risk, PID-Recycle Liveness & Empty-State Honesty**:
   - `MenuBarController.runDitingCapture` serialized all CLI calls on one serial queue (blocking actions during an `8s` Checkup), read `stdout` then `stderr` sequentially without a watchdog or cancel action, checked `kill(pid, 0)` without verifying `daemon.flock`, created watch dirs without `0o700`, and rendered a fabricated `100/100 [A]` when `weekly == nil`, raw English checkup reasons under `zh`, and an unbounded findings list.
5. **Checkup AirPlay/Tapo False Positives, Companion `.seq` UI-Thread `fsync()` & Legacy `diting-tianer.app` Copy**:
   - `_collect_lan_hosts()` omitted `BonjourPoller`, port `554` flagged AirPlay/RAOP (`AirTunes`/`AirPlay`/`Shairport`) speakers/TVs/Macs, and bare `"tapo"` in `_CAMERA_UPNP_NEEDLES` flagged Tapo smart plugs/bulbs.
   - `DesktopStatusThrottle` omitted initial RTT availability from its change signature (delaying mobile RTT by `300s`), `CompanionSink` called synchronous `fsync()` on `.seq` on every UI-thread `offer()`, and `_run_remote_checkup` coerced an active-but-quiet `[]` BLE list to `None`.
   - Several user-facing guidance strings still named `diting-tianer.app`, TUI `HelpScreen` lacked `w` / `daemon` / `report` / `outages`, `WeeklyReportScreen` loaded synchronously on the UI thread, `analyze`/`troubleshoot` did not fall back to `daemon-events.jsonl`, and Homebrew Cask upgrades needed `launchctl` + daemon/Menu Bar restore.

## What Changes

- **Calibrated Link Probing, Outage Tracking & Weekly Scoring (`src/diting/latency.py`, `outage_log.py`, `capture.py`, `tui/app.py`, `weekly_report.py`, `daemon.py`)**:
  - Pass BSD-correct `["/sbin/ping", "-n", "-c", "1", "-i", "0.1", "-W", "1000", "-t", "1", ip]` (and `"-n", "-i", "0.1"` for `/sbin/ping6`), discard scheduler-inflated `_tcp_probe_once` timings (`elapsed_s > timeout_s * 1.25`) while keeping `lost=False`, and upgrade `render_launchd_plist` to `"ProcessType": "Standard"` + `"AssociatedBundleIdentifiers": ["dev.ccy.diting.desktop"]`.
  - Add topological WAN-healthy router CoPP suppression and injectable-clock sleep/suspend reset + `12s` post-wake grace in `OutageTracker` (suppressing matching `loss_burst` / `latency_spike` alerts in both `CaptureEngine` and `DitingApp`).
  - Normalize `weekly_report` penalties per monitored day, weight outages by duration (`<15s` `0.6`, `15-60s` `1.5`, `>=60s` `3.0`), deduplicate `loss_burst` events overlapping recorded outages, scale latency spikes to `~15/day` for `-15` cap, emit `daily_scores` only for observed days when telemetry exists, and parse both flat `FamiliarityStore` dicts and legacy `"records"` wrappers.
- **Instant `daemon.lock` Cold-Start & Release Runner (`src/diting/daemon.py`, `cli/daemon_cmd.py`, `cli/args.py`, `.github/workflows/release.yml`)**:
  - Acquire `daemon.lock` + write `"warming_up": True` `daemon-status.json` immediately on `run_daemon_async` entry before heavy imports and scene probing, reuse a single `MacOSWiFiBackend`, raise `start_daemon(wait_s=20.0)` with fast-fail `proc.poll()` exit detection, poll lock readiness in `install_launch_agent`, and use `macos-14` in `release.yml` to match `docs/RELEASE.md` and avoid `macos-15` runner starvation.
- **Menu Bar Concurrency, Cancelable Checkup, `daemon.flock` Liveness, Honesty & ZH Localization (`helper/Sources/diting-tianer/`)**:
  - Dispatch `runDitingCapture` on a concurrent queue, drain `stdout`/`stderr` pipes concurrently via `DispatchGroup` with a `35s` watchdog, and make inline Checkup cancelable via `Cancel` / `xmark` (restoring `.transient` popover).
  - Verify live daemons via non-blocking `flock(LOCK_EX | LOCK_NB)` probe on `daemon.flock` (falling back to `kill(pid, 0)` only when `daemon.flock` is absent) and enforce `0o700` directory creation in `DirectoryFileWatcher`.
  - Render calm parenthesised italic empty copy when `weekly == nil`, display top 1–2 `topUnconfirmed` lingering devices, unify header status dot with `dotStateForSnapshot`, localize structured checkup reasons & CLI error fallbacks in ZH, and bound checkup findings inside a `220 pt`-capped `ScrollView`.
- **Checkup Precision, Companion Batch `.seq` / Fast RTT & Surface Copy Polish (`src/diting/camera_checkup.py`, `companion/`, `cli/`, `tui/`, `update.py`, `scripts/render_homebrew_cask.py`, `i18n.py`)**:
  - Wire `BonjourPoller` in `_collect_lan_hosts()`, exclude AirPlay/RAOP (`AirTunes`/`AirPlay`/`Shairport`) RTSP responses and non-camera port-554-only classified hosts (`speaker`/`tv`/`laptop`/`desktop`/`phone`/`tablet`/`printer`), and tighten `"tapo"` to `("tapo c", "tapo-c")`.
  - Add RTT availability + weekly grade to `DesktopStatusThrottle`, allocate `seq` in memory under `CompanionSink._lock` and persist `.seq` once per `flush()` batch, and pass `[]` (not `None`) for `ble_devices` in `_run_remote_checkup` when BLE is active.
  - Complete user-facing `diting-tianer.app` → `diting.app` copy sweep (EN + ZH), mention `diting daemon` in `companion status`, update `HelpScreen` + async `WeeklyReportScreen`, fall back to `~/.diting/logs/daemon-events.jsonl` in `analyze`/`troubleshoot`, and add `launchctl: "dev.ccy.diting.daemon"` + daemon/Menu Bar restore to Homebrew Cask upgrades.

## Non-Goals

- No wire-breaking changes to `src/diting/companion/protocol/` JSON Schemas or golden fixtures.

## Surfaces

- **CLI**: `diting daemon` instant lock + readiness polling; `diting report` calibrated scoring & real `FamiliarityStore` parsing; `diting checkup` AirPlay/Tapo false-positive elimination; `diting analyze` & `diting troubleshoot` fallback to `daemon-events.jsonl`; `diting update` Homebrew daemon/Menu Bar restore; `diting.app` guidance copy sweep (EN + ZH).
- **TUI**: `OutageTracker` CoPP & sleep/wake guards; non-blocking in-memory `CompanionSink` `.seq` allocation; off-UI-thread `WeeklyReportScreen`; updated `HelpScreen` (`w`, `daemon`, `report`, `outages`, `diting.app`).
- **Daemon**: `<10 ms` `daemon.lock` + `"warming_up": True` status snapshot before heavy imports; single `MacOSWiFiBackend` reuse; `"ProcessType": "Standard"` + `AssociatedBundleIdentifiers`; `<2s` initial RTT sync to mobile.
- **Menu Bar**: Concurrent CLI execution + dual-pipe `DispatchGroup` drain + `35s` watchdog; cancelable inline Checkup; `daemon.flock` PID-recycle proof liveness; `0o700` watcher dirs; honest empty weekly state + `topUnconfirmed` preview + unified status dot + ZH checkup reason localization + `220 pt` scrollable findings.
- **Relay**: Not applicable — blind store-and-forward Worker/DO/D1 contracts remain unchanged.
- **Mobile**: Consumes existing additive protocol-v4 `desktop_status` (receiving initial RTT in `<2s` and calibrated `weekly_summary` scores/device counts without protocol schema edits).
