## ADDED Requirements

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
