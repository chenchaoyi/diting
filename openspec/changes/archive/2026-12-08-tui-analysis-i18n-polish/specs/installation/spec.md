## ADDED Requirements

### Requirement: Explicit mirror preference in release tag lookup and lean macOS CI
`fetch_latest_tag()` SHALL honor `DITING_INSTALL_MIRROR=ghproxy` directly without first waiting on a direct `api.github.com` timeout, and PR CI SHALL consolidate macOS helper and Python test execution onto a single `macos-15` runner to avoid arm64 runner-pool starvation.

#### Scenario: Explicit ghproxy mirror skips direct GitHub API
- **WHEN** `DITING_INSTALL_MIRROR=ghproxy` is set and `fetch_latest_tag()` runs
- **THEN** it resolves the latest tag through the mirror redirect chain without requesting `api.github.com` first
