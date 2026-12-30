# macos-helper Specification Delta

## ADDED Requirements

### Requirement: Unified diting.app bundle SHALL provide Menu Bar UI, TCC onboarding, and headless CLI subcommands
The Swift bundle under `helper/` SHALL build `diting.app` (`CFBundleIdentifier`
`dev.ccy.diting.desktop`, executable `diting-app`, `LSUIElement=true`), retiring
`diting-tianer` user-facing naming while `_helper.find_helper()` retains
fallback discovery for legacy `diting-tianer.app` installations. Short-lived CLI
subcommands (`scan`, `connection`, `ble-scan`, `camsnap`, `camstream`, status
probes, `notify`, `associate`) SHALL execute and exit without single-instance
blocking. Launching `diting.app` without a CLI subcommand SHALL run a
single-instance `NSStatusItem` Menu Bar controller reading
`~/.diting/daemon-status.json` on menu open, and SHALL present the TCC
permission onboarding window when `--setup` is passed or required TCC grants are
`notDetermined`.

#### Scenario: find_helper prefers diting.app and falls back to legacy diting-tianer.app
- **WHEN** `diting.app` exists alongside or instead of `diting-tianer.app`
- **THEN** `_helper.find_helper()` resolves `diting.app/Contents/MacOS/diting-app`, and falls back to `diting-tianer.app/Contents/MacOS/diting-tianer` only when `diting.app` is absent
