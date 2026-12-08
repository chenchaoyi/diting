# Tasks: Live Morning Self-Test Fixes & Polish (`v2.2.5`)

- [x] Consolidate all `at_launch` BLE events into a single `session start` census fold and keep `EventsPanel` chronologically sorted
- [x] Narrow `_looks_like_rotating_id()`, exclude ephemeral tokens from `familiarity_key()`, normalize `Apple Inc.` → `Apple, Inc.`, localize `BLEDetailScreen` type/class, and deduplicate trivial `LANDetailScreen` `vendor_raw`
- [x] Add ICMP-reachable gateway fallback in `LANInventoryPoller` and fix `1 host` singular in LAN diagnostics
- [x] Add `device_class` and `battery_pct` to `_ble_device_to_dict()`, plus `SIBYL`/`Wuqi` vendor patterns and common named `device_class` fallbacks in `ble.py`
- [x] Support `diting companion status --json`, readable `replay` formatting for `link_sample`/`scan_summary`, and ZH localization for `troubleshoot` and `analyze` permission status
- [x] Bump version to `2.2.5`, update `tests/TESTING.md` & `docs/zh/TESTING.md`, add regression tests in `tests/test_live_morning_qa_v225.py`, and run `make check`
