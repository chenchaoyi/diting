# Tasks: Clean-Room Convergence P1 Fixes

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with Wave 5 convergence entries.
- [x] Preserve scroll position on same-item `sync_to_app_selection()`, scope background modal syncs, and fix `_section_decoded()` key/value spacing in `src/diting/tui/detail_modals.py` and `src/diting/tui/app.py`.
- [x] Fix BTHome v2 `0x56`/`0x5E` lengths in `src/diting/decoders/bthome.py` and MiBeacon `0x1017`/`0x000F` semantics in `src/diting/decoders/mibeacon.py`.
- [x] Preserve per-service causal callback ordering in `BonjourPoller.events()` (`src/diting/mdns.py`).
- [x] Add `network_changes` label/translation (`troubleshoot_cmd.py`, `i18n.py`) and align `familiarity_key()` docstring (`familiarity.py`).
- [x] Add regression tests in `tests/test_convergence_p1_wave5.py`, run mutation sanity check, and pass `make check`, ZH `pytest`, and regression snapshots.
