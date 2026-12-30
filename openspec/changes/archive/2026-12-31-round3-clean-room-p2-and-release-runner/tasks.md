# Tasks: Round 3 Clean-Room P2 Convergence & macOS 15 Release Runner

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add regression & class-wide guard tests for TUI `desktop_status` `rtt_ms`, Swift `localizeCheckupTitle` BLE tracker titles, and retired GitHub Actions runner labels, and verify red-to-green mutation sanity
- [x] 1.2 Fix `DitingApp._maybe_offer_tui_desktop_status` (`rtt_ms`), expand `localizeCheckupTitle` in `MenuBarPopoverView.swift`, migrate `.github/workflows/release.yml` + `docs/RELEASE.md` + `docs/zh/RELEASE.md` + changelogs to `macos-15`, and pass `make check`
