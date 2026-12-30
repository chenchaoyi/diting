## ADDED Requirements

### Requirement: Homebrew Cask upgrades SHALL manage launchctl daemon lifecycle and restore active services
`scripts/render_homebrew_cask.py` SHALL declare `launchctl: "dev.ccy.diting.daemon"` alongside `quit: "dev.ccy.diting.desktop"` in the Cask `uninstall` stanza. `update.run_homebrew_upgrade()` SHALL snapshot pre-upgrade `launchd` plist, daemon, and Menu Bar liveness before invoking `brew upgrade --cask diting` and best-effort restore active daemon (`diting daemon install` / `restart`) and Menu Bar (`open -g -n`) afterwards.

#### Scenario: Homebrew Cask renders launchctl and quit uninstall directives
- **WHEN** `scripts/render_homebrew_cask.py` renders `Casks/diting.rb`
- **THEN** the `uninstall` stanza includes both `launchctl: "dev.ccy.diting.daemon"` and `quit: "dev.ccy.diting.desktop"` and passes `ruby -c`
