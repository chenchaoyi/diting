## 1. Implementation

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with single-pass analysis test entries.
- [x] 1.2 Split `src/diting/analyze.py` into `src/diting/analysis/` (`models.py`, `parsing.py`, `aggregators.py`, `heuristics.py`, `anonymize.py`, `render.py`, `llm.py`, `__init__.py`) and keep `src/diting/analyze.py` as a forwarding facade.
- [x] 1.3 Refactor `analyze()` and `_run_heuristics()` to parse each event timestamp once in a single pass across all accumulators.
- [x] 1.4 Update `tests/test_i18n.py` AST audit guard to scan `src/diting/analysis/*.py` and add single-pass regression test in `tests/test_analyze.py`.
- [x] 1.5 Validate OpenSpec, run `make check`, and archive change.
