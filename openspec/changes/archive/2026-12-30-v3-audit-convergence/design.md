# Design: v3 Desktop & Companion Audit Convergence

## 1. Lock-Free Control Dispatch & End-to-End v4 Handlers
- `CameraSessionDriver.tick()` drains encrypted commands from `CompanionSink`, acquires `self._lock` only for `_seen_ids` replay checks and `camera.*` stream lifecycle mutations, collects `(FEEDBACK_COMMANDS | CONTROL_COMMANDS)` envelopes, and invokes `self._on_command(cmd)` **after** releasing `self._lock` so slow probes (`lan.port_scan`, `checkup.run`) never stall live camera frame pumping or `camera.stop`.
- `apply_control_command()` wraps command execution in a top-level fail-closed `try/except Exception` returning `_emit_ack(..., ok=False)`, validates `checkup_result` / `command_ack` against `validate_event`, triggers an immediate best-effort `sink.flush()`, and calls `on_lan_dirty` (`LanSnapshotThrottle.force_next()` + immediate cached LAN re-publish on `device.alias` / `familiarity.trust`).
- Both `CaptureEngine` and `DitingApp` wire `on_checkup_run` using `run_room_checkup` (bounded 4.0s duration, reusing cached Wi-Fi/BLE/LAN context where available) converted via `build_checkup_result_payload`.

## 2. Companion Hot-Reload & Change-Driven `desktop_status`
- `CaptureEngine.reconcile_companion()` compares the live `CompanionState` (`channel`, `relay_url`, `device_id`) from `diting-companion.json` against `self._companion_sink`; whenever pairing appears, disappears, or rotates channels, it tears down stale flush/command tasks and hot-attaches a fresh `CompanionSink` without restarting `diting daemon`.
- `DesktopStatusThrottle` emits `desktop_status` immediately when structural state changes (`online`, `link_state`, `scene`, `ssid`, `bssid`, `camera_enabled`, `lan_count`, `recent_outages`, or `|Δble_count| >= 5`) and throttles unchanged steady-state heartbeats to `300.0s` (5 min), plus emits a final `online=False` status on graceful daemon/TUI shutdown.

## 3. Daemon Lifecycle, Cross-Process `FamiliarityStore` & Outage Union
- `daemon.lock` uses an open file descriptor locked with `fcntl.flock(LOCK_EX | LOCK_NB)` alongside JSON PID + `lstart` metadata; `install_launch_agent()` stops any unmanaged daemon before `launchctl bootstrap`.
- `daemon_cmd.py` passes explicit CLI `scene` (`None` when omitted) to `install_launch_agent` / `start_daemon`, leaving runtime scene resolution to `diting daemon run`, and `_resolve_scene_at_startup` evaluates `gateway_mac` and `WPA2 Enterprise` / BSSID-density heuristics even when `connection.ssid` is `None`.
- `FamiliarityStore.flush()` holds an advisory lockfile (`<store>.lock`), merges newer peer mutations (`alias`, `trust_state`, `trusted`, `muted_until`, sightings) when the on-disk file changed since load, and atomically writes `0600` JSON.
- `OutageTracker.observe_link_state("disassociated")` clears in-flight `router`/`wan` loss-burst trackers so Wi-Fi disconnects are attributed once to `wifi`, and `summarize_outages()` computes `total_downtime_s` from the union of clamped `[started_at, ended_at]` intervals.

## 4. Swift `diting.app` Menu Bar & Onboarding Re-Entry
- `HelperAppDelegate` allocates a fresh `CLLocationManager` per window presentation, increments `windowGeneration` on open/close to invalidate stale 4s auto-close timers, and advances immediately when `authorizationStatus != .notDetermined`.
- `MenuBarController` clears live Wi-Fi/LAN/BLE rows when `daemonRunning == false`, reads `companionPaired`/`cameraEnabled` strictly from `diting-companion.json`, checks `kill(pid, 0) == 0` (without `EPERM`), expands CLI discovery paths, and localizes Terminal launcher prompts.
