# Design: Calibrate Health Scoring, Instant Daemon Cold-Start, Menu Bar Concurrency & Checkup Precision

## 1. Five-Part Link Health, Outage & Weekly Score Calibration

1. **BSD `/sbin/ping` & Scheduler Stall Guard (`src/diting/latency.py`)**:
   - On macOS, `/sbin/ping -t` specifies timeout in seconds (whereas `-m` sets IP TTL). Passing `["/sbin/ping", "-n", "-c", "1", "-i", "0.1", "-W", "1000", "-t", "1", ip]` bounds each gateway probe strictly to `1s` without reverse-DNS lookups; `/sbin/ping6` receives `["-n", "-c", "1", "-i", "0.1", ip]`.
   - In `LatencyPoller._tcp_probe_once`, socket timeout is `self._timeout_s` (`1.0s`). If `sock.connect()` succeeds yet `elapsed_s > self._timeout_s * 1.25`, the excess elapsed time came from OS thread scheduling after kernel handshake completion rather than wire RTT. Returning `LatencySample(..., rtt_ms=None, lost=False)` records reachability (`0%` loss) without polluting rolling medians, MAD jitter, or `detect_latency_spike()` (avoiding both multi-second spikes and artificial `1000 ms` capped spikes).
2. **Topological Gateway CoPP Suppression & Sleep/Suspend Reset (`src/diting/outage_log.py`, `capture.py`, `tui/app.py`)**:
   - `OutageTracker` accepts injectable `monotonic` and `wall_clock` callables.
   - Whenever `(dt_wall - dt_mono) > 5.0` (lid-close sleep where `CLOCK_UPTIME_RAW` pauses) or `dt_mono > 20.0` between consecutive probe ticks (process suspend), `OutageTracker` discards in-flight `_active`, `_consec_losses`, and `_first_loss_ts` and arms a `12.0s` post-wake grace window (`_wake_grace_until_mono`) during which Wi-Fi re-association and DHCP/ARP re-learning are not billed as outages or `loss_burst` events.
   - `OutageTracker` tracks `_last_wan_ok_mono` / `_last_wan_ok_ts`. When `"wan"` succeeded within `5.0s` and `_consec_losses.get("wan", 0) == 0`, `"router"` ICMP echo drops cannot represent a broken forwarding plane (packets are transiting the router to WAN) and are suppressed as control-plane CoPP rate-limiting across both `OutageRecord` creation and `"router"` `loss_burst` alerts. When `"wan"` is unconfigured or also losing probes, `"router"` outages record normally.
3. **Duration-Weighted, Rate-Normalized Weekly Score (`src/diting/weekly_report.py`)**:
   - `_read_recent_log_events` inspects the first timestamp of each candidate `.jsonl` file alongside tail events so `earliest_observed_utc` accurately reflects when telemetry began even on quiet logs.
   - Outages weight by duration (`<15s`: `0.6`, `15–60s`: `1.5`, `>=60s`: `3.0`) and normalize per monitored day (`monitored_days >= 1.0`).
   - `loss_burst` log events falling within `[outage.started_at - 5s, outage.ended_at + 5s]` are excluded from `burst_penalty` so recorded outages are never double-charged.
   - `latency_spike` penalty scales by daily rate (`1.0 pt` per spike/day up to `15.0` cap at `15+ spikes/day`), and `_score_to_grade` maps `>=90 A`, `>=75 B`, `>=60 C`, `>=45 D`, `<45 F`.
   - `_analyze_familiarity_devices` accepts both flat `FamiliarityStore.flush()` top-level dicts and legacy `{"records": {...}}` documents.

## 2. Instant Daemon Cold-Start & Cross-Process `daemon.flock` Protocol

- `run_daemon_async` acquires `daemon.lock` / `daemon.flock` and writes an initial `"warming_up": True` `daemon-status.json` *before* importing PyObjC/CoreWLAN/OUI/NaCl modules or resolving startup scene, and reuses a single `MacOSWiFiBackend` across `_resolve_scene_at_startup(..., backend=wifi_backend)` and `CaptureEngine`.
- `MenuBarController.readLiveMenuSnapshot` probes `<stateDir>/daemon.flock` with non-blocking `flock(fd, LOCK_EX | LOCK_NB)` when `daemon.flock` exists: `EWOULDBLOCK` proves a live `diting daemon` holds the kernel lock, while immediate acquisition (`0`, immediately unlocked with `LOCK_UN`) proves the lock is orphaned even if the PID in `daemon.lock` was recycled. To prevent a microsecond probe window from racing a concurrent `diting daemon start`, `acquire_daemon_lock` retries transient `BlockingIOError` briefly (`3 × 5 ms`) before raising `DaemonError`.

## 3. Menu Bar Concurrency, Cancelable Checkup & Bounded Scroll Layout

- `MenuBarController.runDitingCapture` runs on `DispatchQueue.global(qos: .userInitiated)`, drains `stdout` and `stderr` pipes concurrently via `DispatchGroup` (eliminating `>64 KiB` pipe buffer deadlocks), enforces a `35s` watchdog timeout, and exposes `activeCheckupProcess` termination via `Cancel` / `xmark` (immediately restoring `popover.behavior = .transient`).
- `MenuBarPopoverView` uses `ViewThatFits(in: .vertical)` wrapping a `220 pt` `ScrollView` for checkup findings so 1–4 findings size naturally while large finding sets cap at `220 pt` without clipping the footer on 13" displays.

## 4. Checkup Precision & Companion Batch `.seq` Persistence

- `camera_checkup` pumps `BonjourPoller` during `_collect_lan_hosts()`, strips AirPlay/RAOP RTSP responses (`AirTunes`, `AirPlay`, `Shairport`) and abstains on port-554-only hosts positively classified as `speaker`/`tv`/`laptop`/`desktop`/`phone`/`tablet`/`printer`, and narrows `"tapo"` to `("tapo c", "tapo-c")`.
- `CompanionSink` allocates monotonic `seq` numbers in memory under `_lock` and persists `.seq` once per `flush()` batch on the background worker thread, removing synchronous `fsync()` from UI/event-loop `offer()` calls while guaranteeing `.seq` hits disk before network POSTs and never resurrecting `.seq` after external `clear_state()`.
