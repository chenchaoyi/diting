# Proposal: CLI, Capture, Companion & Frozen Packaging Hardening (Wave 7)

## Why

A deep adversarial audit of the CLI entrypoints, detached capture lifecycle, companion commands/runtime, update/install flow, and frozen PyInstaller build surfaced six P1 and six P2 bugs:

1. **Frozen PyObjC `--collect-all` no-ops**: `scripts/build_frozen.py` passes PyPI distribution names (`pyobjc_core`, `pyobjc_framework_Cocoa`, `pyobjc_framework_CoreWLAN`, `pyobjc_framework_SystemConfiguration`) instead of importable Python package names (`objc`, `Cocoa`, `Foundation`, `CoreWLAN`, `SystemConfiguration`), causing PyInstaller to skip collecting them.
2. **TUI startup permission probe stalls when Bluetooth is powered off or zero APs are visible**: `_ensure_helper_ready()` still uses functional probes (`has_permission()` / `has_bluetooth_permission()`), which fail with exit 4 when Bluetooth is powered off and can stall startup for 180 s or stack TCC prompts instead of using the read-only `permission.detect_caps()` probes.
3. **Detached capture path & stop races**: `SessionStore.start()` stores relative `--out` paths (breaking `capture tail`/`status` from other working directories) and accepts directories; `SessionStore.stop()` marks `"stopped"` immediately after `SIGTERM` without waiting for the stream process to exit (allowing concurrent writers on `stop && start`) and swallows `PermissionError`.
4. **Corrupt companion state & stale TUI subtitle**: Corrupt `diting-companion.json` crashes `companion pair` and `companion unpair` instead of allowing recovery, and `subtitle_chip()` still renders `companion: on` after an external/remote unpair.
5. **CLI ergonomics & localization gaps**: `diting stream --help` / invalid flags trigger `_resolve_scene_and_lan()` (CoreWLAN + ARP + scene banner) before validating arguments; `diting capture <action> --help` rejects `--help`; `capture tail` uses strict UTF-8 text reads and re-stats before `-f` follow; `companion camera on/off` exits 0 when unpaired and maps `not_paired`/`error` to Camera permission denial copy; `update.py` skips direct `releases/latest` redirect fallback on `api.github.com` 403 rate limits; `install.sh` ignores `DITING_LANG` and leaves `?`/`#` suffixes on redirect tags; startup scene reasons, `gateway MAC`, and `DITING_LAN_PROBE` `on`/`off` defaults are unlocalized, and detached captures do not inherit `DITING_LANG`.

## What Changes

- **Frozen build (`scripts/build_frozen.py`)**: Replace PyPI dist names with importable PyObjC package names (`objc`, `Cocoa`, `Foundation`, `CoreWLAN`, `SystemConfiguration`) and assert `importlib.util.find_spec(pkg) is not None` for every `--collect-all` package.
- **Permission readiness (`src/diting/cli/setup_cmd.py`)**: Use `permission.detect_caps()` + read-only `location_status()` / `bluetooth_authorization_status()` probes in `_ensure_helper_ready()` (falling back to legacy probes only on older helpers).
- **Capture sessions (`src/diting/sessions.py`, `src/diting/cli/capture_cmd.py`)**: Resolve `capture_path` to an absolute path, reject directories on `start`, wait boundedly for process exit (with zombie check + `SIGKILL` escalation + explicit `PermissionError` failure) in `stop()`, use binary UTF-8-replace tail reads with cursor `(lines, pos, inode)` passed into `_follow_capture()`, support `capture <action> --help`, and forward `DITING_LANG` into detached capture subprocesses.
- **Companion CLI & runtime (`src/diting/cli/companion_cmd.py`, `src/diting/companion/state.py`, `src/diting/companion/runtime.py`)**: Recover cleanly from corrupt `diting-companion.json` in `pair`/`unpair`, exit 1 on unpaired `companion camera on`/`off`, handle `not_paired`/`error` distinctly, and display `companion: unpaired` in `subtitle_chip()`.
- **CLI stream, update, installer & i18n (`src/diting/cli/main.py`, `src/diting/cli/sensors_cmd.py`, `src/diting/cli/args.py`, `src/diting/scene.py`, `src/diting/update.py`, `src/diting/i18n.py`, `install.sh`)**: Validate `stream` args / `--help` before `_resolve_scene_and_lan()`; allow direct `LATEST_PAGE_URL` redirect fallback on API failure; honor `DITING_LANG` and strip `?`/`#` redirect suffixes in `install.sh`; localize scene reasons, `gateway MAC`, and `on`/`off` with EN↔ZH parity.

## Impact

- Affected specs: `installation`, `permission-setup`, `capture-sessions`, `companion-bridge`, `remote-camera`, `cli`.
- No wire protocol or schema version bumps.
