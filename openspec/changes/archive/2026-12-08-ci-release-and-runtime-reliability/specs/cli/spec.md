## ADDED Requirements

### Requirement: Destructive CLI subcommands SHALL honor `--help` in any position, validate flags before mutating state, enforce positive PIDs, and align exit codes with contracts

The CLI SHALL print help without side effects when `-h`/`--help` appears after a subcommand action, validate `--relay` before deleting an existing pairing, require `pid > 0` before signalling processes in `SessionStore`, exit `1` from `diting setup --json` when not ready, validate `capture start` flags before spawning, handle log rotation in `capture tail -f`, accept `replay --speed 0` while rejecting non-finite values, and prevent contradictory `troubleshoot` verdicts.

#### Scenario: `companion unpair --help` prints help without unpairing
- **WHEN** a user runs `diting companion unpair --help` or `diting companion pair --help`
- **THEN** the command prints help and exits 0 without deleting any pairing state or remote channel

#### Scenario: `SessionStore` rejects non-positive or boolean PIDs
- **WHEN** a capture session record contains `pid <= 0` or a boolean
- **THEN** `pid_alive()` returns `False` and `stop()` never calls `os.kill`

#### Scenario: `capture start` rejects invalid flags before spawning
- **WHEN** a user runs `diting capture start --name bad --sensors bogus` or `--duration bogus`
- **THEN** the command exits 2 without spawning a background process
