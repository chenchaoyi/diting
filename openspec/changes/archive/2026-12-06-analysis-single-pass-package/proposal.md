# Change: Modularize `diting.analyze` into `diting.analysis` with single-pass parsing and aggregation

## Why

`src/diting/analyze.py` has grown to 3,200+ lines combining data models, timestamp parsing, 10+ aggregators, heuristics, anonymization, terminal/Markdown/JSON rendering, and LLM bundle formatting in one file. Worse, `analyze()` walked the full `events` list up to 13 times and re-parsed every event's ISO-8601 timestamp up to 9 times via `_parse_ts()`, creating unnecessary latency and CPU work on multi-day JSONL captures.

## What Changes

- Split `src/diting/analyze.py` into a cohesive `src/diting/analysis/` package (`models.py`, `parsing.py`, `aggregators.py`, `heuristics.py`, `anonymize.py`, `render.py`, `llm.py`, `__init__.py`), keeping `src/diting/analyze.py` as a thin backward-compatible re-export facade with `__setattr__` forwarding so existing callers and monkeypatches work unchanged.
- Refactor `analyze()` into a single-pass event walk that parses each event's timestamp at most once (feeding core stats, observability, cross-session accumulators, and heuristics from the single parsed pass without redundant `fromisoformat` calls), while preserving every standalone `aggregate_*` API and byte-identical report output.
- Update the i18n AST coverage guard (`tests/test_i18n.py`) to scan `src/diting/analysis/*.py` alongside `cli.py`.
- Add unit tests verifying single-pass timestamp parsing (`<= len(events)` calls) and exact output parity against the existing baseline.

## Impact

- Affected specs: `analyze`
- Affected code: `src/diting/analysis/*`, `src/diting/analyze.py`, `tests/test_i18n.py`, `tests/test_analyze.py`, `tests/TESTING.md`, `docs/zh/TESTING.md`
