## 1. Implementation

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with `stable_id`, `replay`, and `troubleshoot` test entries.
- [x] 1.2 Implement local salted truncated HMAC `stable_id` in `familiarity.py`, `event_log.py`, `events_schema.py`, `analysis/parsing.py`, and `analysis/anonymize.py`.
- [x] 1.3 Implement `diting replay` (`src/diting/cli/replay_cmd.py`) and `diting troubleshoot` (`src/diting/cli/troubleshoot_cmd.py`) and wire them into `cli/registry.py`, `cli/main.py`, `cli/__init__.py`, and `i18n.py`.
- [x] 1.4 Update `README.md` and `docs/zh/README.md` with `replay` and `troubleshoot`.
- [x] 1.5 Add unit tests, verify mutation sanity, validate & archive OpenSpec, and pass `make check`.
