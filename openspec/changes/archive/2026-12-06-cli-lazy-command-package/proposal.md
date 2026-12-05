# Change: Split `diting.cli` into modular command package with lazy backend and deferred scene detection

## Why

`src/diting/cli.py` (2,682 lines) mixes command registry metadata, global flag parsing, sensor snapshots, streaming, calibration, log analysis, companion pairing, detached capture sessions, permission setup, self-update, and TUI bootstrap in a single module. Moreover, it eagerly imports `MacOSWiFiBackend` (PyObjC / CoreWLAN) at module import time and runs synchronous `_resolve_scene_at_startup()` (CoreWLAN + ARP lookup) before dispatching even pure-offline commands like `--help`, `capabilities`, `analyze`, `companion`, `capture`, or `update`.

## What Changes

- Convert `src/diting/cli.py` into the `src/diting/cli/` package (`registry.py`, `args.py`, `sensors_cmd.py`, `analyze_cmd.py`, `companion_cmd.py`, `capture_cmd.py`, `setup_cmd.py`, `main.py`, `__init__.py`) with a `_CliPackage(types.ModuleType).__setattr__` forwarding facade so all existing imports and monkeypatches keep working transparently.
- Make `MacOSWiFiBackend` lazy-loaded via `_get_wifi_backend()` instead of eager top-level import, so importing `diting.cli` or running `--help` / `--version` / `capabilities` / `analyze` / `companion` / `capture` / `update` never imports `diting.macos_backend`.
- Defer `_resolve_scene_at_startup()` and LAN probe resolution to commands that actually consume scene defaults (default TUI launch and `stream` / deprecated aliases `watch`/`monitor`), driving subcommand dispatch from a canonical handler table aligned with `_COMMANDS`.
- Update `tests/test_i18n.py` AST audit guard to scan `src/diting/cli/*.py` and add unit tests verifying lazy `MacOSWiFiBackend` import and deferred scene resolution on `--help` / `capabilities` / `analyze`.

## Impact

- Affected specs: `cli`
- Affected code: `src/diting/cli/*`, `tests/test_cli.py`, `tests/test_i18n.py`, `tests/TESTING.md`, `docs/zh/TESTING.md`
