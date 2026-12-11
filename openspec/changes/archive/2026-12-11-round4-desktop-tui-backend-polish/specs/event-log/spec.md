## ADDED Requirements

### Requirement: EventLogger recovers file writes after a transient rotation error
If `EventLogger` closes its file sink during rotation and reopening the rotated path raises a transient `OSError`, subsequent emitted events SHALL attempt lazy reopen of the owned file path (until `close()` is explicitly called) rather than permanently disabling disk logging for the remainder of the session.

#### Scenario: Transient rotation failure recovers on next write
- **WHEN** log rotation fails once to reopen the log file with `OSError` and a subsequent event is emitted once the filesystem error clears
- **THEN** `EventLogger` reopens the file and persists the subsequent event
