## ADDED Requirements

### Requirement: Release packaging and installation SHALL avoid redundant macOS runner acquisitions and tolerate slow-but-healthy downloads

The release workflow SHALL run Linux-capable checks on `ubuntu-latest` and run macOS verification + packaging on a single `macos-15` runner with parallel pytest and SwiftPM caching, and `install.sh` SHALL use stall-based speed timeouts rather than a 20-second wall-clock cap for release tarballs.

#### Scenario: `install.sh` reports Download OK only after download succeeds
- **WHEN** `install.sh` downloads a release tarball
- **THEN** curl uses stall-based timeout flags (`--speed-limit` / `--speed-time`) with an extended `--max-time` and prints step 3 `[OK]` only after the download completes
