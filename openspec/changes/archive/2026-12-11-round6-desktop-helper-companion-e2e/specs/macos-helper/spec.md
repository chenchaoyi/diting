## ADDED Requirements

### Requirement: LaunchServices helper wrappers propagate inner error exit codes and JSON errors
When `diting-tianer` launches inner `associate`, `scan`, or `connection` workers via `/usr/bin/open -W`, the outer wrapper SHALL inspect the inner JSON payload and exit non-zero whenever an error occurred, and `_helper.py` SHALL inspect JSON `code`/`error` fields so `associate` error codes and scan failures are never masked by `open`'s exit status `0`.

#### Scenario: Associate auth_failed propagates even when outer exit is 0
- **WHEN** `diting-tianer associate` emits `{"ok": false, "code": "auth_failed", "error": "wrong password"}`
- **THEN** `_helper.associate()` returns `AssociateResult(ok=False, error_code="auth_failed", error_message="wrong password")`
