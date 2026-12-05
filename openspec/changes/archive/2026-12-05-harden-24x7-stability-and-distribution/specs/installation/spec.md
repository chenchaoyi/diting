## ADDED Requirements

### Requirement: Self-update SHALL fetch tag-pinned `install.sh` with CN mirror fallback and `install.sh` SHALL roll back on swap failure
`diting update` (`update.py`) SHALL fetch `install.sh` pinned to the resolved release tag (`raw.githubusercontent.com/{repo}/{tag}/install.sh`) rather than mutable `main`, and SHALL support the same `DITING_INSTALL_MIRROR` proxy fallback chain used by `install.sh`. `install.sh` SHALL roll back `${INSTALL_PREFIX}.old` and `${DST_BUNDLE}.old` if moving the staged replacement into place fails.

#### Scenario: run_installer requests tag-pinned install.sh and falls back to mirror
- **WHEN** `run_installer("v2.1.5")` runs and direct GitHub fetch fails while a mirror succeeds
- **THEN** it fetches `.../v2.1.5/install.sh` via the mirror and executes it with `DITING_VERSION=v2.1.5`
