# Tasks

- [x] 1. Fix `conn is not None` association predicate in `src/diting/capture.py`, wire `observe_link_state` + `_daemon_active` store suppression in `src/diting/tui/app.py`, and add fast post-setup status publish in `src/diting/daemon.py`.
- [x] 2. Update `MenuBarController.swift` companion config resolution (`~/.config/diting/diting-companion.json`, `"channel"`) and TCC-redacted Wi-Fi display, and rebuild `make helper`.
- [x] 3. Document and add regression + class-wide guard tests in `tests/TESTING.md`, `docs/zh/TESTING.md`, and `tests/test_stage3_daemon_and_menubar.py` (verified with mutation sanity).
