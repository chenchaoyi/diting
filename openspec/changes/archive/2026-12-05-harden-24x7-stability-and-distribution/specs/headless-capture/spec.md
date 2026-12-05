## ADDED Requirements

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
