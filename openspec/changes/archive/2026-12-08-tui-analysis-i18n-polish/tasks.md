# Tasks: TUI, Analysis, i18n & CLI Polish (`v2.2.4`)

- [x] Fix Bonjour `by-host` selection, click, lookup, pruning, and `s` toggle reset in `src/diting/tui/app.py`
- [x] Harden `CompanionScreen` async/mount lifecycle, stop companion timers on unpair, and clear `_app_joining_to` on join success
- [x] Fix 6 GHz band classification, band-scoped channel load, PSC channel recommendations, and display in `scoring.py` and `app.py`
- [x] Fix the four TUI CJK cell-width alignment bugs (`_scan_line`, `_bonjour_by_host_rows`, `_help_content`, `_ble_section_header`)
- [x] Fix `analysis` UTF-8 tail decoding, null event types, router-scoped loss-burst heuristic, timezone heuristic, and `--since` `session_meta` carry-forward
- [x] Complete ZH i18n parity (`link`, `Confirm`, `LANProbeConsentScreen`, checkup camera reasons/errors, `setup` labels, plain Rich `Text`), `DITING_INSTALL_MIRROR=ghproxy` fast-path, `stream`/`capture` CLI flag plumbing, CI macOS runner consolidation, and version bump to `2.2.4`
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add regression tests in `tests/test_tui_analysis_i18n_v224.py`, and run `make check`
