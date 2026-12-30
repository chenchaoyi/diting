# headless-capture Specification

## Purpose
Non-interactive headless capture engine powering `diting stream` and managed background capture sessions without the TUI.

## Requirements

### Requirement: A headless capture engine SHALL assemble the full sensor set below the UI

diting SHALL provide a headless `CaptureEngine` that assembles and drives the
project's sensors — Wi-Fi, latency, RF/environment, BLE, LAN, and mDNS/Bonjour —
without any Textual / widget coupling, emitting through a single `EventLogger`.
The engine SHALL accept a selected sensor set and construct only those pollers,
running each as an independent async consumer that drains the poller's
transition events and routes them to the matching `EventLogger.emit_*` method.

The engine is the headless capture path's single assembly point; the TUI MAY
retain its own poller wiring (convergence is not required by this capability).

#### Scenario: Engine drives the requested sensors
- **WHEN** the engine is constructed with sensors `wifi`, `rf`, `ble`
- **THEN** it constructs the Wi-Fi, environment, and BLE pollers (and not the LAN or mDNS pollers) and runs a consumer for each

#### Scenario: No UI coupling
- **WHEN** the engine runs in a process with no Textual app
- **THEN** it emits events purely through the `EventLogger` and never references a widget, panel, or event ring

### Requirement: Headless capture SHALL emit the same canonical JSONL schema as the TUI

The events the engine emits SHALL be byte-compatible with the canonical
event-log schema written by the TUI's `--log` path and consumable by `analyze`
without the reader being able to tell which path produced them. When BLE / LAN /
mDNS sensors are active the engine SHALL emit their device-discovery events —
BLE device seen/left, LAN host seen/left/dhcp-rotation, Bonjour service
seen/left — and SHALL emit `network_change` on a gateway shift, using the same
`emit_*` methods and event types the TUI uses.

#### Scenario: A capture round-trips through analyze
- **WHEN** a headless capture writes JSONL to a file and that file is passed to `diting analyze`
- **THEN** analyze parses every line and produces a report, identically to a TUI `--log` capture of the same events

#### Scenario: Device-discovery events are emitted headless
- **WHEN** a BLE device graduates the presence gate during a headless capture with the `ble` sensor active
- **THEN** a `ble_device_seen` line is written to the stream, identical in shape to the TUI-emitted line

### Requirement: `session_meta.monitors` SHALL report the sensors actually wired

The engine SHALL build the `session_meta` `monitors` manifest from the resolved
sensor set, so each monitor's `active` flag and its parameters (Wi-Fi scan
interval, BLE presence gate, latency targets) reflect what the engine actually
started. A sensor that was requested but could not start SHALL be reported
inactive. The manifest SHALL NOT hard-code a sensor as active or inactive
independent of what ran.

#### Scenario: Manifest reflects the active set
- **WHEN** a headless capture runs with sensors `wifi,latency,rf,ble`
- **THEN** the `session_meta.monitors` manifest reports `ble` active (with its presence gate) and `lan` inactive

#### Scenario: Requested-but-unavailable sensor is inactive
- **WHEN** the `ble` sensor is requested but no helper with a BLE-scan subcommand is available
- **THEN** the `session_meta.monitors` manifest reports `ble` inactive

### Requirement: Each sensor SHALL degrade gracefully without taking down the others

The engine SHALL skip a sensor that cannot start — missing helper, denied
permission, or scene-gated LAN probing off — emitting a one-line stderr note
while the remaining sensors keep running, and the stdout JSONL stream SHALL NOT
be interrupted by the failure. A poller that raises at runtime SHALL end its own
consumer without cancelling the others. LAN active-probing SHALL honour the same
scene / `DITING_LAN_PROBE` gate the TUI honours; with probing off, passive LAN
discovery still runs.

#### Scenario: BLE unavailable, the rest keep streaming
- **WHEN** a capture requests `wifi,ble` but the BLE helper is missing
- **THEN** a one-line note goes to stderr, `ble` is marked inactive in the manifest, and Wi-Fi events continue on stdout

#### Scenario: A runtime poller error is isolated
- **WHEN** one sensor's poller raises mid-capture
- **THEN** its consumer ends, the other sensors keep emitting, and stdout JSONL stays valid

### Requirement: The engine SHALL construct the Bonjour poller before LAN and share it

Because LAN host enrichment reads the Bonjour poller's state, the engine SHALL
construct the Bonjour/mDNS poller before the LAN poller and pass the same
instance into the LAN poller whenever both are active, so LAN keeps its
Bonjour-name enrichment. Latency SHALL be late-bound on the first known gateway
and rebuilt on a gateway change.

#### Scenario: LAN keeps Bonjour enrichment
- **WHEN** a capture runs with both `lan` and `mdns` active
- **THEN** the LAN poller receives the same Bonjour poller instance the engine drives, and LAN hosts can carry Bonjour-derived names

### Requirement: The engine SHALL tear down cleanly and bounded

On cancellation or completion the engine SHALL cancel and await its consumer
tasks, stop the Bonjour and LAN pollers, flush the companion sink and
familiarity store, and close the `EventLogger` — leaving no orphaned task or
unflushed buffer. A `--duration`-bounded capture SHALL exit on its own after the
window.

#### Scenario: Bounded capture exits and flushes
- **WHEN** a `--duration 10s` headless capture reaches its window
- **THEN** the engine cancels its consumers, stops the pollers, flushes the familiarity store, closes the logger, and the process exits 0

#### Scenario: No orphaned tasks after teardown
- **WHEN** the engine finishes a run
- **THEN** no consumer task or child poller task remains running

### Requirement: CaptureEngine SHALL run InsightEngine, ThreatEngine, and periodic familiarity flush alongside sensor consumers
`CaptureEngine` SHALL observe emitted events through both `InsightEngine` and `ThreatEngine`, periodically collect and emit synthesized `InsightEvent`s (including `critical` threats) through `EventLogger.emit_insight` and optional macOS notifications, periodically flush `FamiliarityStore` during long runs, and include `magnitude_db` in `rf_stir` notification payloads.

#### Scenario: Headless capture emits threats and flushes familiarity
- **WHEN** `CaptureEngine` observes events triggering a threat or insight during a capture run
- **THEN** the synthesized `insight` event is logged and forwarded to registered observers

### Requirement: Long-running pollers, clocks, and panels SHALL enforce bounded state and clean subprocess teardown
`BLEPoller`, `EnvironmentMonitor`, `SilenceClock`, `EventsPanel`, and poller `asyncio.Queue`s SHALL bound their in-memory structures so 24×7 runs do not grow unboundedly. `lan.py:_ping_one` SHALL terminate and reap its subprocess on `asyncio.CancelledError` and re-raise cancellation; `_watchdog._macos_notify` SHALL kill and reap timed-out helper subprocesses.

#### Scenario: Cancelled ping reaps subprocess and propagates CancelledError
- **WHEN** a task awaiting `_ping_one` is cancelled while `ping` is still running
- **THEN** the subprocess is killed/reaped and `asyncio.CancelledError` propagates

### Requirement: diting daemon SHALL manage a user-level launchd background sentinel with lockfile coexistence
`diting daemon` SHALL manage a user-level macOS `launchd` LaunchAgent
(`dev.ccy.diting.daemon`) supporting `install`, `uninstall`, `start`, `stop`,
`restart`, `status`, `logs`, and `run` (with `--json`). While running, the
daemon SHALL hold a PID-and-start-time-verified `~/.diting/daemon.lock`, write
atomic `0600` status snapshots to `~/.diting/daemon-status.json`, and service
companion v4 telemetry and commands. When `DitingApp` (TUI) starts while an
external `diting daemon` holds `daemon.lock`, the TUI SHALL suppress its own
duplicate companion sink/command polling and surface `daemon: active` in its
subtitle.

#### Scenario: TUI detects active daemon and suppresses duplicate companion sink
- **WHEN** `daemon.lock` references a live external PID with matching `pid_start_time` and `DitingApp` initializes
- **THEN** `is_daemon_running()` returns true, `DitingApp` leaves `_companion_sink` disabled to avoid sequence conflicts, and the subtitle includes `daemon: active`

#### Scenario: Stale daemon lock from dead or reused PID is ignored
- **WHEN** `daemon.lock` references a non-existent PID or mismatched `pid_start_time`
- **THEN** `is_daemon_running()` returns false and `diting daemon status --json` reports `running: false`

### Requirement: CaptureEngine and daemon status SHALL treat TCC-redacted Wi-Fi connections as associated
When `MacOSWiFiBackend.get_connection()` returns a non-null `Connection` whose `ssid` and `bssid` are `None` due to macOS Location Services TCC redaction, `CaptureEngine.snapshot_status()` and `OutageTracker.observe_link_state()` SHALL classify `link_state` as `"associated"` rather than `"disassociated"`, and `DitingApp` SHALL suppress duplicate on-disk `OutageStore` writes while an external `diting daemon` holds `daemon.lock`.

#### Scenario: Redacted SSID connection reports associated link_state without false outage
- **WHEN** `CaptureEngine` observes `Connection(ssid=None, bssid=None, rssi_dbm=-47, router_ip="11.10.128.1")`
- **THEN** `snapshot_status()["link_state"]` is `"associated"` and `OutageTracker` does not start a `"disassociated"` outage

### Requirement: Background daemon SHALL keep scene resolution dynamic, prevent split-brain writes, and deduplicate steady-state telemetry
`diting daemon install` and `diting daemon start` SHALL omit `--scene` from `ProgramArguments` unless explicitly specified on the CLI so `diting daemon run` resolves scenes dynamically (including `gateway_mac` and `WPA2 Enterprise` heuristics when `ssid` is TCC-redacted); `install_launch_agent` SHALL stop any unmanaged daemon before `launchctl bootstrap` while `run_daemon_async` holds a non-blocking `fcntl.flock` on `daemon.lock`; `desktop_status` heartbeats SHALL emit immediately on meaningful state changes (including `online: false` on graceful stop) and every 300s in steady state; `FamiliarityStore.flush()` SHALL merge concurrent on-disk peer mutations under an advisory lock; and `summarize_outages()` SHALL compute total downtime over the union of overlapping outage intervals.

#### Scenario: Unspecified daemon install preserves dynamic scene detection and union downtime
- **WHEN** `diting daemon install` runs without `--scene` on a TCC-redacted `WPA2 Enterprise` network and overlapping `router` + `wan` outages occur
- **THEN** `dev.ccy.diting.daemon.plist` omits `--scene`, `diting daemon run` auto-detects `office`, and `summarize_outages()` counts overlapping downtime intervals once

### Requirement: Daemon status publishing SHALL initialize post-setup connection state before writing `daemon-status.json`
`CaptureEngine` SHALL expose an idempotent `prepare()` phase that queries the initial Wi-Fi association (`startup_conn`) and companion pairing state before `diting daemon` writes its first `daemon-status.json` snapshot, and `diting daemon` SHALL trigger a debounced (`<= 1.0 s`) status snapshot update whenever Wi-Fi association or gateway/WAN latency transitions occur so consumers never observe a false startup `"disassociated"` window when Wi-Fi is connected.

#### Scenario: Associated Mac writes `"associated"` on the very first `daemon-status.json` snapshot
- **WHEN** `diting daemon` starts while the Mac is associated to `"OfficeNet"`
- **THEN** the initial `daemon-status.json` written on startup already carries `"link_state": "associated"` and `"ssid": "OfficeNet"`

### Requirement: Background daemon SHALL acquire lock before heavy imports and run under Standard launchd QoS
`run_daemon_async` SHALL acquire `daemon.lock` / `daemon.flock` and write an initial `"warming_up": true` `daemon-status.json` snapshot prior to importing radio/crypto/OUI modules or running startup scene resolution, and SHALL reuse a single `MacOSWiFiBackend` instance across startup scene resolution and `CaptureEngine`. `render_launchd_plist` SHALL configure `"ProcessType": "Standard"` and `"AssociatedBundleIdentifiers": ["dev.ccy.diting.desktop"]`. `start_daemon` SHALL wait up to `20.0s` by default while failing fast (`< 0.5s`) if a detached child exits early, and `install_launch_agent` SHALL poll for lock readiness after `launchctl bootstrap`.

#### Scenario: Detached daemon child exits immediately on startup error
- **WHEN** `start_daemon(use_launchctl=False)` spawns a child process that exits non-zero within `50 ms`
- **THEN** `start_daemon` detects `proc.poll() is not None` and returns `started: False` in under `0.5s` rather than waiting for the full timeout

### Requirement: Weekly network report SHALL calibrate duration-weighted scores without double-counting and parse flat FamiliarityStore files
`build_weekly_report` SHALL normalize incident penalties per monitored day, weight outages by duration (`< 15s` `0.6 pt`, `15–60s` `1.5 pts`, `>= 60s` `3.0 pts`), exclude `loss_burst` events overlapping recorded `OutageRecord` intervals from duplicate burst penalties, scale `latency_spike` penalties by daily rate (`~15 spikes/day` to reach the `-15` cap), emit `daily_scores` only for days within the observed telemetry span when telemetry exists, and read device records from both flat top-level `FamiliarityStore.flush()` JSON files and legacy `{"records": {...}}` wrappers.

#### Scenario: High-uptime week with brief micro-blips and real FamiliarityStore file
- **WHEN** `build_weekly_report` evaluates a 7-day window at `99.9%` uptime with brief `< 15s` blips, overlapping `loss_burst` log entries, and a flat `FamiliarityStore.flush()` file containing unconfirmed LAN hosts
- **THEN** the report scores Grade `A` or `B` (`>= 75`) and populates `new_lan_count`, `unconfirmed_lan_count`, and `top_unconfirmed` accurately

### Requirement: Room checkup SHALL enrich LAN hosts with Bonjour and exclude AirPlay RTSP and non-camera Tapo devices
`camera_checkup._collect_lan_hosts()` SHALL run `BonjourPoller` alongside `LANInventoryPoller`. `camera_checkup` SHALL exclude AirPlay/RAOP RTSP banners (`AirTunes`, `AirPlay`, `Shairport`) on TCP `554`, abstain on port-554-only hosts positively classified as `speaker`, `tv`, `laptop`, `desktop`, `phone`, `tablet`, or `printer` lacking camera-specific evidence, and match `"tapo c"` / `"tapo-c"` rather than bare `"tapo"` in UPnP signatures.

#### Scenario: HomePod on port 554 and Tapo smart plug on LAN
- **WHEN** `assess_lan_host_camera` evaluates an Apple speaker answering `Server: AirTunes/770.8.1` on TCP `554` and a `Tapo P110` smart plug advertising UPnP
- **THEN** both hosts return `None` while a `Tapo C200` camera or ONVIF/RTSP IP camera is flagged
