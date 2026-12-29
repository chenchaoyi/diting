# Change: BLE Permission Observability and Scan Error Localization

## Why

Live post-install self-testing of `diting 2.3.6` under fresh macOS TCC state
(where `diting-tianer.app` has not yet been granted Bluetooth permission)
exposed three user-facing blind spots:

1. `diting checkup` silently reports `Verdict: CLEAR` and `BLE devices: 0`
   with no note when Bluetooth permission is `not_determined`, `restricted`,
   `unavailable`, `incompatible`, or powered off (`error`), because
   `_collect_ble_devices()` only checks `perm == "denied"` and does not fall
   back to `poller.permission_state` or `_helper.bluetooth_authorization_status()`.
   Users can mistakenly conclude that BLE tracker detection ran and found
   nothing.
2. `diting scan` emits untranslated English sensor error strings under
   `DITING_LANG=zh` (for example `错误：BLE unavailable (Bluetooth permission:
   not_determined) ...`), because `_print_scan_human()` prints `val["error"]`
   verbatim instead of localizing structured error strings while keeping
   `--json` stable English.
3. `session_meta.permissions` and `diting analyze` only record and render
   `permissions.location`, omitting `permissions.bluetooth` when BLE is active.
   As a result, `diting analyze` prints `ble: monitored · 0 events → none seen`
   even when Bluetooth permission was missing during the session.

## What Changes

- **Room checkup BLE permission parity (`camera_checkup.py`, `checkup_cmd.py`)**:
  Mirror `_scan_ble`'s permission diagnostics in `_collect_ble_devices()` (using
  `poller.permission_state` and non-blocking `asyncio.to_thread` lookup of
  `_helper.bluetooth_authorization_status()` when `perm == "unknown"` and no
  devices were seen), surfacing explicit notes for `denied`, `not_determined`,
  `restricted`, `incompatible`, `unavailable`, and `error`, and localizing them
  in `checkup_cmd.py` human output while preserving stable English `--json`.
- **Localized `diting scan` human error output (`sensors_cmd.py`, `i18n.py`)**:
  Wrap `_helper.bluetooth_authorization_status()` in `asyncio.to_thread` inside
  `_scan_ble()`, and add `_localize_scan_error()` in `sensors_cmd.py` so human
  output translates structured sensor errors under `DITING_LANG=zh` while
  `--json` keeps stable English strings.
- **Bluetooth permission in `session_meta` & `analyze` (`capture.py`, `tui/app.py`, `analysis/render.py`)**:
  Record read-only `permissions.bluetooth` (`granted` / `denied` / `restricted`
  / `not_determined`) in `session_meta` when BLE is active and the helper
  supports `bluetooth-authorization`. Render `bluetooth permission` /
  `蓝牙权限` in `diting analyze` coverage output and change the zero-event BLE
  coverage verdict from `none seen` to `permission required` (`需要蓝牙权限`)
  when Bluetooth permission was not granted.

## Impact

- Affected specs: `cli`, `analyze`, `i18n`.
- Affected code: `src/diting/camera_checkup.py`, `src/diting/cli/checkup_cmd.py`,
  `src/diting/cli/sensors_cmd.py`, `src/diting/capture.py`,
  `src/diting/tui/app.py`, `src/diting/analysis/render.py`,
  `src/diting/i18n.py`.
- Backwards compatible: JSON schemas stay strictly additive (`permissions.bluetooth`
  optional string); existing `--json` error messages remain stable English.
