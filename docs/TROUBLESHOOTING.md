# Troubleshooting & recurring pitfalls

Single-language engineering log (EN only — intentionally exempt from `docs/zh/`
parity). Record recurring symptoms, root causes, and concrete checks here so
neither humans nor agents re-learn the same failure twice.

---

## `openspec validate --specs --strict` fails with 30+ `Requirement text is very long (>500 characters)` warnings

- **Symptom**: Running bare `openspec validate --specs --strict` fails on
  unchanged legacy specs after `@fission-ai/openspec` updates.
- **Root cause**: Floating `@fission-ai/openspec@^1` / `2.x` added a prose-length
  WARNING; under `--strict`, warnings become errors.
- **Must-check**: Always run `python3 scripts/openspec_check.py --specs` (and
  `--changes`). It pins `@fission-ai/openspec@2.2.0`, parses `--json` output to
  separate launcher crashes (exit 2) from spec errors (exit 1), and exempts only
  the legacy `>500 chars` prose-length warning while keeping every other warning
  and error blocking.

## `tests/test_splash.py` fails in non-interactive shells (`TERM=dumb`)

- **Symptom**: `test_run_with_splash_tier_b_narrow` and
  `test_run_with_splash_callable_falsy_marks_step_failed` fail with empty `output`
  when `TERM=dumb`.
- **Root cause**: Rich treats `TERM=dumb` as a dumb terminal even when
  `force_terminal=True` is passed, suppressing interactive Live/control output.
- **Must-check**: Run tests with a normal `TERM` or ensure `splash.py` routes
  `console.is_dumb_terminal` to Tier C and tests isolate `TERM`.

## macOS Location / Bluetooth / Camera TCC grants reset after rebuilding the helper

- **Symptom**: Wi-Fi scan turns `(redacted)` or BLE/Camera returns denied after
  upgrading or rebuilding `helper/diting-tianer.app`.
- **Root cause**: Ad-hoc signing (`codesign --sign -`) changes the bundle's
  `cdhash` whenever the binary or `Info.plist` changes; macOS invalidates prior
  TCC grants tied to the old `cdhash`.
- **Must-check**: Run `diting setup` once after rebuilding/upgrading the helper.
  In release builds, preserve the single universal2 helper built with
  `DITING_HELPER_UNIVERSAL=1` (pass `DITING_SKIP_HELPER_BUILD=1` to
  `scripts/package_release.sh`) so both arm64 and x86_64 tarballs share the same
  helper `cdhash`.

## `relay/` changes merged to `main` are not live on Cloudflare

- **Symptom**: Desktop or mobile sees 404 or old behaviour after merging a
  `relay/` PR.
- **Root cause**: Merging to `main` does not auto-deploy the Cloudflare Worker
  or run D1 migrations.
- **Must-check**: Deploy explicitly from `relay/`:
  `npm run migrate:remote && npm run deploy`.

## `tui_snapshot.py --mode regression` exits 0 even when assertions fail

- **Symptom**: CI `regression` job turns green despite failed visual assertions.
- **Root cause**: `scripts/tui_snapshot.py --mode regression` only returns exit
  code `1` when `--check` is passed.
- **Must-check**: Always invoke `scripts/tui_snapshot.py --mode regression --check`.
