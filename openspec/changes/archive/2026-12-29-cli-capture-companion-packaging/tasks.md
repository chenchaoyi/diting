# Tasks: CLI, Capture, Companion & Frozen Packaging Hardening (Wave 7)

- [x] Update `scripts/build_frozen.py` `--collect-all` PyObjC package names and add `find_spec` invariant test in `tests/test_build_frozen.py`.
- [x] Migrate `_ensure_helper_ready()` in `src/diting/cli/setup_cmd.py` to `permission.detect_caps()` read-only probes with legacy fallback.
- [x] Harden `src/diting/sessions.py` and `src/diting/cli/capture_cmd.py` (absolute `capture_path`, reject directory `--out`, bounded `stop()` exit wait + `SIGKILL` + `PermissionError` error, binary `tail_lines` / `tail_lines_with_cursor` + gap-free `-f`, `capture <action> --help`, forward `DITING_LANG`).
- [x] Harden `src/diting/cli/companion_cmd.py`, `src/diting/companion/state.py`, and `src/diting/companion/runtime.py` (corrupt state recovery in `pair`/`unpair`, exit 1 on unpaired `camera on`/`off`, explicit `not_paired`/`error` messages, `companion: unpaired` subtitle chip).
- [x] Pre-validate `stream` flags / `--help` before `_resolve_scene_and_lan()` in `src/diting/cli/main.py` and `src/diting/cli/sensors_cmd.py`.
- [x] Fix `src/diting/update.py` direct `LATEST_PAGE_URL` fallback on API failure, and update `install.sh` to honor `DITING_LANG` and strip `?`/`#` redirect suffixes.
- [x] Localize startup scene reasons, `gateway MAC`, and `DITING_LAN_PROBE` `on`/`off` defaults in `src/diting/scene.py`, `src/diting/cli/args.py`, and `src/diting/i18n.py` with full EN/ZH parity.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add regression tests in `tests/test_cli_capture_companion_wave7.py`, and run mutation sanity check + `make check` (EN + ZH + snapshots).
