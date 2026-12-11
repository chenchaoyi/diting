# Change: Round 4 Desktop TUI, Backend, Scoring, Companion & i18n Hardening

## Why

A Round 4 deep code audit of Desktop TUI, core backend modules, CLI commands, and cross-repo companion paths uncovered 5 P1 bugs (TUI `LatencyPoller` not stopping on Wi-Fi disconnect, missing `MacOSWiFiBackend.get_scan_results()` breaking startup office scene detection, unreachable `EventLogger` reopen recovery after transient rotation `OSError`, 6 GHz band mislabeling / cross-band co-channel scoring penalty, and UI-thread `SCDynamicStore` churn in `wan_skipped_reason`), 2 cross-repo P1 gaps (mid-session remote-camera preset changes ignored by `CameraSessionDriver`, and `follows_you` omitting non-secret BLE display cues), and 10 verified P2 correctness, layout, and localization issues.

## What Changes

- **TUI & Scoring**:
  - Stop `LatencyPoller` and clear latency aggregates when Wi-Fi disconnects in `DitingApp._consume_latency_events`.
  - Pass `band=band` in `_link_score`'s `_channel_load` call and use `_band_bucket(r)` across `WifiDetailScreen`.
  - Guarantee two-space label/value separation in `BLEDetailScreen`, `WifiDetailScreen`, and `BonjourDetailScreen`; widen `_COL_LAN_CLASS` to 10; align `EventsScreen._baseline_table` stirring threshold with `DEFAULT_SPIKE_MIN_DB` / `DEFAULT_SPIKE_RATIO`; localize `{n} samples`, BLE `service_category`, and Bonjour event strip categories; convert roam timestamps via `_ev_ts`; render abstained Bonjour TXT keys in raw table via `decode_txt_with_keys`; guard `CompanionScreen` presence polls with a generation counter and validate new relay URLs before deleting old channels on re-pair.
- **Backend, Logger & Latency**:
  - Add non-blocking `MacOSWiFiBackend.get_scan_results()` and validate IPv4 gateways in `_get_default_router()`.
  - Allow `EventLogger` to recover after a transient rotation `OSError` via `_can_write_file()` + `_closed`.
  - Cache `LatencyPoller.wan_skipped_reason` per DNS refresh interval and reuse a cached `SCDynamicStore` handle.
  - Guard `BonjourPoller._start_browser` stop race, distinguish `"probe"` active keepalives from `"update"` so removed services cannot resurrect, and emit sanitized `evicted.name` on TTL expiry.
  - Make `scenes_config.load_scenes_registry()` fail-soft on directories / `OSError` / `UnicodeDecodeError`, and keep `troubleshoot slow --json` recommendations English under `DITING_LANG=zh`.
- **Cross-Repo Companion**:
  - Restart stream in `CameraSessionDriver` when `camera.start` arrives with different preset `args` mid-session.
  - Propagate non-secret `name`/`vendor`/`device_type` cues on `ThreatEngine` `follows_you` threats.

## Surfaces

- **Desktop (`src/diting/`, `tests/`, `docs/zh/TESTING.md`)**: TUI, backend, latency, event_log, mdns, scenes_config, troubleshoot, companion camera driver, threats, i18n.
- **Relay**: No changes.
- **Mobile (`../diting-mobile`)**: Paired Round 4 mobile PR will follow immediately.
