## Tasks

- [x] Validate session names in `SessionStore.read_record()`, `delete_record()`, and `write_record()`, rejecting `.`, `..`, and path-separating names.
- [x] Validate `st.qr_uri()` before persisting in `CompanionScreen._content()` and render errors inline.
- [x] Implement `--json` output in `diting companion camera {status|on|off}`.
- [x] Expand `~` in `EventLogger.to_path()` and `cli/args._resolve_log_path()`.
- [x] Add `NetworkChangeEvent`, `InsightEvent`, and `LANActiveProbeConsentedEvent` to `events._event_to_dict()`.
- [x] Add regression tests in `tests/test_round8_sessions_companion_events.py` and update `tests/TESTING.md` / `docs/zh/TESTING.md`.
