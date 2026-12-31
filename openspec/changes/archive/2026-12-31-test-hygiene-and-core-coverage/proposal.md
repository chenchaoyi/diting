# Proposal: Test Hygiene, Bidirectional Governance & Core Sensing/SLA Coverage

## Why

A quantitative branch-coverage run (`81%` overall) and full-repo test audit across Python, Swift `DitingAppCore`, and Cloudflare Worker `relay/` uncovered:
1. Obsolete/fragile tests and governance drift: tautological assertions (`enqueued == []` + invalid tuple mock transport in `test_runtime_reliability_v224.py`), assertion-free duplicate full-Textual boots (`test_tui_smoke.py`), non-hermetic `/tmp/diting-install-test-home` (`test_install.py`), Python `.read_text()` substring greps against `.swift`/`.sql` files, 6 overwritten `openspec_check.py` gate tests, and 44 stale `::test_*` references in `TESTING.md`.
2. Missing core behavioral tests that exposed 8 latent production bugs: cross-midnight outages omitted from subsequent daily buckets (`weekly_report.py`), window-straddling outages dropped by `OutageStore.read_recent()` (`outage_log.py`), unpadded/uppercase `"2:0:0:0:0:0"` BSSID bypassing redaction in `CachedScanRecord` (`_dynamic_store.py`), stale mDNS state across `CaptureEngine` network changes (`capture.py`), missing `-n` DNS-disable flag in `quick_ping`/`_ping_one` (`lan_actions.py`/`lan.py`), duplicate-IP ghost hosts across DHCP lease reuse or gateway MAC changes (`lan.py`), unmapped CoreWLAN `"Personal"`/`"Enterprise"`/`"OWE"` strings in `ThreatEngine._security_rank` (`threats.py`), and `daemon.start_daemon()` failing to auto-refresh legacy `ProcessType=Background` LaunchAgent plists (`daemon.py`).

## What Changes

- Prune tautological/duplicate/fragile source-grep tests, make PTY installer tests hermetic, restore `openspec_check.py` unit tests, add a repo-wide static guard banning POSIX `exec VAR=val cmd`, and upgrade `scripts/check_test_architecture.py` to enforce bidirectional `TESTING.md <-> disk` file & `::test_*` function traceability.
- Fix all 8 core production defects across `weekly_report.py`, `outage_log.py`, `_dynamic_store.py`, `capture.py`, `lan_actions.py`, `lan.py`, `threats.py`, and `daemon.py` (with minimal `internal` visibility hooks in Swift `DitingAppCore` for compiled XCTests).
- Add high-value behavioral tests across core SLA/outage math, `SCDynamicStore` bplist & `MacOSWiFiBackend`, `CaptureEngine` multi-poller lifecycle, loopback HTTP/SOAP/UDP/RTSP gateway & camera probes, RFC 6455 WS framing & `.seq` crash recovery, 14-decoder BLE fuzzing, compiled Swift `HelperCoreTests.swift`, and Cloudflare `relay.test.js` D1 migrations/APNs JWT/ChannelHub WS security.

## Surfaces

- **CLI**: `diting report`, `diting outages`, `diting lan`, and `diting daemon`/`sensors` gain cross-midnight/window-straddling accuracy, `-n` ping responsiveness, and expanded CLI subcommand test coverage.
- **TUI**: Benefits from `_dynamic_store` unpadded redacted-BSSID filtering, `lan_actions.quick_ping -n`, `LANInventoryPoller` duplicate-IP eviction, and `ThreatEngine` CoreWLAN security-downgrade coverage.
- **Daemon**: `CaptureEngine._fire_network_change()` now resets `_bonjour` on network transitions alongside calibrated multi-day `weekly_summary`.
- **Menu Bar**: `DitingAppCore` helpers (`decodeBeaconIEs`, `acquireMenuBarSingleInstanceLock`, `sweepStaleHelperTempFiles`, `camSnapDownscale`, `associateExitCode`, `parseNotifyArgs`, `detectHelperLang`) gain compiled Swift XCTests (`HelperCoreTests.swift`).
- **Relay**: `relay/test/relay.test.js` verifies real `migrations/0001..0006_*.sql`, APNs JWT cache/403 invalidation, `ChannelHub` cross-channel WS spoofing rejection, and concurrent command-drain atomicity.
- **Mobile**: Paired sibling change in `diting-mobile` fixes `BleStalkingMonitor` corrupt-prefs hydration, executes compiled iOS Swift NSE `SecretBoxCrypto.swift` against shared `protocol/` golden vectors, and adds core WSS+HTTP & loopback socket suites.
