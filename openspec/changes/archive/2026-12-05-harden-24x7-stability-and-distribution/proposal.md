# Proposal: Harden 24x7 runtime stability, headless pipeline parity, sanitization, and installer rollback

## Why

Long-running 24×7 operation (`diting` TUI and `diting stream` / `diting capture`) and self-update distribution still carry reliability and safety debt (`W-P1-6`, `W-P2-1`):

1. **Headless vs TUI pipeline split**: `CaptureEngine` lacks `InsightEngine`, `ThreatEngine`, periodic `FamiliarityStore.flush()`, and omits `magnitude_db` in `rf_stir` macOS notifications.
2. **Unbounded 24×7 memory & disk growth**: `BLEPoller` identifier sets, `EnvironmentMonitor` BSSID map, `SilenceClock`, `EventsPanel` (`RichLog`), and all poller `asyncio.Queue`s have no upper bound; JSONL log files have no size-based rotation.
3. **Subprocess leaks, PID reuse risk & terminal injection**: `lan.py:_ping_one` swallows `asyncio.CancelledError` and leaks running `ping` subprocesses; `_watchdog.py:_macos_notify` does not kill timed-out helper subprocesses; `sessions.py` sends `SIGTERM` without verifying PID start time against PID reuse; untrusted SSIDs, BLE names, hostnames, and UPnP strings are not stripped of ANSI escape / control characters at ingestion.
4. **Mutable update script & non-atomic rollback**: `update.py` fetches `install.sh` from mutable `main` with no CN mirror fallback, and `install.sh` does not roll back on failed install/helper swap.

## What Changes

- Wire `InsightEngine`, `ThreatEngine`, periodic `FamiliarityStore.flush()`, and `rf_stir.magnitude_db` into `CaptureEngine`.
- Bound `BLEPoller`, `EnvironmentMonitor`, `SilenceClock`, `EventsPanel`, and poller queues; add size-based JSONL log rotation (`DITING_LOG_MAX_MB`, `0600`) to `EventLogger`.
- Fix `lan.py:_ping_one` cancellation cleanup, `_watchdog.py` timeout kill, `sessions.py` PID start-time verification, and central ANSI/control-char sanitization (`sanitize_text`) across Wi-Fi/BLE/Bonjour/LAN ingestion.
- Pin `update.py` to tag-locked `install.sh` URLs with CN mirror fallback, and add swap-failure rollback to `install.sh`.

## Impact

- Improves 24×7 stability, headless feature parity, terminal/log safety, and upgrade resilience with zero breaking CLI or wire changes.
