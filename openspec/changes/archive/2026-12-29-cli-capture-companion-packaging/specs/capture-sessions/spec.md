## ADDED Requirements

### Requirement: Capture sessions SHALL normalize paths, reject directory outputs, wait on stop, and tail cleanly
`SessionStore.start()` SHALL resolve `capture_path` to an absolute path, reject existing directories as `--out` with a clear error (CLI exit 2), and propagate `DITING_LANG` into detached `stream` subprocesses. `SessionStore.stop()` SHALL propagate `PermissionError` as `SessionError` rather than marking `"stopped"`, wait boundedly for the signalled process to exit (accounting for zombie state), and escalate to `SIGKILL` if the process ignores `SIGTERM`. `capture tail` SHALL decode bytes with UTF-8 replacement, pass the exact `(pos, inode)` cursor from initial tail into `-f` follow so no lines are missed across the handoff, and `diting capture <action> --help` SHALL print capture help and exit 0.

#### Scenario: Relative --out is resolved to absolute and directories are rejected
- **WHEN** `SessionStore.start()` is called with a relative `--out` path
- **THEN** the recorded `capture_path` is absolute
- **AND** passing an existing directory as `--out` raises `SessionError` (CLI exit 2)

#### Scenario: stop waits for exit and surfaces PermissionError
- **WHEN** `SessionStore.stop()` signals a running session
- **THEN** it waits until the process exits (escalating to `SIGKILL` after timeout) before marking `"stopped"`, and raises `SessionError` on `PermissionError`

#### Scenario: capture tail -f continues from exact initial cursor
- **WHEN** lines are appended after `tail_lines_with_cursor()` reads the file
- **THEN** `_follow_capture()` resumes from the returned `(pos, inode)` without dropping lines or crashing on invalid UTF-8 bytes
