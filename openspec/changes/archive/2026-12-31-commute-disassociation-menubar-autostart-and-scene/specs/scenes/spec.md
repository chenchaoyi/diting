## ADDED Requirements

### Requirement: Unpinned scene classification SHALL dynamically re-evaluate on Wi-Fi network transitions
Whenever the active scene was not explicitly pinned via `--scene` (`SOURCE_CLI`) or `DITING_SCENE` (`SOURCE_ENV`), `CaptureEngine`, `diting daemon`, and `DitingApp` SHALL re-evaluate `scenes.yaml` and `classify_environment()` when the associated Wi-Fi network changes (`ssid`, `security`, or `router_ip`) and when the first non-empty Wi-Fi scan completes on a newly associated SSID. When the resolved scene changes (for example, commuting from `WPA2 Enterprise` `"office"` to personal home Wi-Fi `"home"`), the runtime SHALL update `current_scene()`, adjust unpinned `BLEPoller` presence gate and `LANPoller` active-probe defaults, and publish the updated `"scene"` in `daemon.lock`, `daemon-status.json`, and companion `desktop_status`.

#### Scenario: Commuting from WPA2 Enterprise office Wi-Fi to personal home Wi-Fi updates daemon scene to home
- **WHEN** `diting daemon run` starts without `--scene` on `"Meituan"` (`WPA2 Enterprise`, resolved `"office"`) and later associates to `"tedo_5G"` (`WPA2 Personal`, `192.168.124.1`, 6 visible BSSIDs)
- **THEN** `CaptureEngine` re-evaluates the scene to `"home"` and `daemon-status.json` + `desktop_status` publish `"scene": "home"`
