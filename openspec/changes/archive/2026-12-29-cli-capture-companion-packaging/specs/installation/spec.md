## ADDED Requirements

### Requirement: Frozen build SHALL collect importable PyObjC package names and installer/updater SHALL honor locale and direct redirect fallbacks
`scripts/build_frozen.py` SHALL pass importable Python package names (`objc`, `Cocoa`, `Foundation`, `CoreWLAN`, `SystemConfiguration`) to PyInstaller `--collect-all` rather than non-importable PyPI distribution names. `update.py:fetch_latest_tag()` SHALL fall back to direct `github.com/<repo>/releases/latest` redirect resolution before or alongside mirrors when `api.github.com` fails (including under `DITING_INSTALL_MIRROR=github`). `install.sh:detect_locale()` SHALL honor `DITING_LANG` ahead of macOS `AppleLanguages`, and `resolve_latest_version()` SHALL strip `?` query and `#` fragment suffixes from redirect tags before version validation.

#### Scenario: PyInstaller collect-all targets are importable packages
- **WHEN** `scripts/build_frozen.py` builds its PyInstaller command
- **THEN** every `--collect-all` package resolves via `importlib.util.find_spec` in the build environment, including `objc`, `Cocoa`, `Foundation`, `CoreWLAN`, and `SystemConfiguration`

#### Scenario: API 403 falls back to direct releases/latest redirect
- **WHEN** `api.github.com` fails with HTTP 403 under `DITING_INSTALL_MIRROR=auto` or `github`
- **THEN** `fetch_latest_tag()` tries the direct `github.com/<repo>/releases/latest` redirect and extracts the tag

#### Scenario: Installer honors DITING_LANG and strips redirect suffixes
- **WHEN** `install.sh` runs with `DITING_LANG=zh` or resolves a redirect ending in `/tag/v2.3.5?foo=1#bar`
- **THEN** `detect_locale()` returns `zh` and `resolve_latest_version()` yields `v2.3.5`
