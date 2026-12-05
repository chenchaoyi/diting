# Tasks: fix-core-bugs-oui-cache-and-i18n

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` for `latency_spike` firing, modal keybinding isolation, anonymous Apple familiarity & local-TZ day bucketing, RFC 6763 mDNS meta-query, cached/deduplicated OUI/UUID loaders, full-repo ZH AST guard, and CJK-safe fast splash.
- [x] Fix `latency_spike` object identity in `src/diting/latency.py`, `src/diting/capture.py`, and `src/diting/tui.py`.
- [x] Fix modal `priority=True` keybinding hijacking in `DitingApp.check_action()` (`src/diting/tui.py`).
- [x] Fix anonymous Apple collapse (`ble:vn:76/`) and local-TZ day bucketing in `src/diting/familiarity.py`.
- [x] Fix mDNS meta-query domain to `_services._dns-sd._udp.local.` in `src/diting/mdns.py`.
- [x] Add stat-keyed `@lru_cache` to OUI / GATT / member-UUID loaders (`src/diting/ble.py`, `src/diting/network.py`), remove duplicate `bluetooth_ouis*.json` files, and update `scripts/refresh_ouis.py`.
- [x] Add all 21 missing ZH catalog entries in `src/diting/i18n.py` and expand the AST guard in `tests/test_i18n.py` to all modules under `src/diting/`.
- [x] Fix CJK cell truncation and remove unconditional per-step sleep in `src/diting/splash.py`.
- [x] Add mutation-verified tests across `tests/test_latency.py`, `tests/test_tui_smoke.py`, `tests/test_familiarity.py`, `tests/test_mdns.py`, `tests/test_network.py`, `tests/test_ble.py`, `tests/test_i18n.py`, and `tests/test_splash.py`.
- [x] Archive the OpenSpec change (`openspec archive fix-core-bugs-oui-cache-and-i18n --yes`) and verify `make check` passes completely.
