## 1. Implementation

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with lazy CLI backend & deferred scene-detection entries.
- [x] 1.2 Split `src/diting/cli.py` into `src/diting/cli/` (`registry.py`, `args.py`, `sensors_cmd.py`, `analyze_cmd.py`, `companion_cmd.py`, `capture_cmd.py`, `setup_cmd.py`, `main.py`, `__init__.py`).
- [x] 1.3 Lazy-import `MacOSWiFiBackend`, defer `_resolve_scene_at_startup()` to TUI and `stream`, and dispatch canonical verbs via handler registry.
- [x] 1.4 Update `tests/test_i18n.py` to scan `src/diting/cli/*.py` and add lazy-import & deferred-scene tests in `tests/test_cli.py`.
- [x] 1.5 Validate OpenSpec, run `make check`, and archive change.
