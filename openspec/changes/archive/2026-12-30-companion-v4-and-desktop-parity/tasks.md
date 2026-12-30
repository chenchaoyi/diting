# Tasks

- [x] 1. Bump `companion-protocol` to v4 (`version.py`, `_schema_spec.py`, `messages.py`, `_generate.py`), regenerate committed schemas/fixtures/manifest, and align `relay/` `SUPPORTED_VERSIONS` + relay vitest suite.
- [x] 2. Extend `FamiliarityStore` with persisted `alias` and tri-state `trust_state` (`confirmed` / `unconfirmed` / `suspicious`), and include them in `lan_bridge.build_lan_snapshot_payload`.
- [x] 3. Implement `src/diting/lan_actions.py` (fail-closed unicast WoL, RFC1918 active-`/24`-gated port scan, safe quick ping) and wire remote v4 command execution + `command_ack` / `desktop_status` / `checkup_result` helpers in `companion/runtime.py`.
- [x] 4. Implement `src/diting/outage_log.py` (`OutageTracker` + bounded `0600` JSONL store) and register `diting outages [--json] [--days N]` in `src/diting/cli/`.
- [x] 5. Add interactive actions (`p` Quick Ping, `s` Port Scan, `w` WoL, `t` Trust cycle, plus alias/trust rows) to `LANDetailScreen` with EN+ZH i18n strings, and wire `OutageTracker` + v4 command dispatch into the TUI.
- [x] 6. Update `tests/TESTING.md` & `docs/zh/TESTING.md`, add comprehensive unit/TUI/relay tests with mutation sanity checks, update README/docs if needed, run `make check`, and archive this OpenSpec change.
