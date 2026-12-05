# Tasks

- [x] 1. Propose OpenSpec delta specs for `headless-capture`, `event-log`, `capture-sessions`, and `installation`
- [x] 2. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with PR 2B test entries
- [x] 3. Add `sanitize_text` and wire across Wi-Fi/BLE/Bonjour/LAN ingestion; fix `lan.py:_ping_one` cancel cleanup, `_watchdog.py` timeout kill, and `sessions.py` PID start-time verification
- [x] 4. Wire `InsightEngine`, `ThreatEngine`, periodic `FamiliarityStore.flush()`, and `rf_stir.magnitude_db` into `CaptureEngine`; add size-based rotation to `EventLogger`; bound 24×7 state maps, `EventsPanel`, and poller queues
- [x] 5. Pin `update.py` to tag-locked `install.sh` + CN mirror fallback and add atomic swap rollback in `install.sh`
- [x] 6. Add unit tests, archive OpenSpec change, and pass full `make check`
