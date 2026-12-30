## ADDED Requirements

### Requirement: Menu Bar Checkup Localizes All Canonical BLE Tracker Titles and Builds on Supported macOS Runners

`MenuBarPopoverView` SHALL localize every canonical unnamed BLE tracker title emitted by `diting checkup --json` when rendering in Chinese, and the release workflow SHALL build universal2 notarized archives on a supported Apple Silicon GitHub Actions runner (`macos-15`).

#### Scenario: Unnamed BLE tracker findings render localized Chinese titles

- **WHEN** `diting checkup --json` emits `Apple AirTag / Find My`, `Apple Find My tracker`, `Google Find My tracker`, `Tile tracker`, `Chipolo tracker`, `Samsung SmartTag`, or `Unknown tracker` and Menu Bar language is Chinese
- **THEN** `localizeCheckupTitle` returns the localized Chinese tracker title with zero raw English fallback
