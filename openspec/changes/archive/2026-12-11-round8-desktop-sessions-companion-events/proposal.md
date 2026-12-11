## Why

Round 8 deep convergence auditing uncovered 3 P1 bugs (`SessionStore` path traversal on read/delete/write, `CompanionScreen._content()` persisting an unvalidated relay URL before `qr_uri()` validation, and missing `--json` handling in `diting companion camera`) plus 2 P2 edge cases (`~` expansion in `EventLogger.to_path()`/`_resolve_log_path()`, and missing event branches in `events.event_to_jsonl()`).

## What Changes

- Validate session names (including rejecting `.` / `..`) across `SessionStore.read_record()`, `delete_record()`, and `write_record()`.
- Validate `st.qr_uri()` before calling `st.save()` / `_reload_companion()` inside `CompanionScreen._content()`, rendering an inline error on failure instead of crashing `compose()`.
- Support `--json` across `diting companion camera {status|on|off}` and error paths.
- Expand `~` in `EventLogger.to_path()` and `cli/args._resolve_log_path()`.
- Serialize `NetworkChangeEvent`, `InsightEvent`, and `LANActiveProbeConsentedEvent` in `events._event_to_dict()` / `event_to_jsonl()`.
