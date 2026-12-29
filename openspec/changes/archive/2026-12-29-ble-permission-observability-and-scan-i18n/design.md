# Design: BLE Permission Observability and Scan Error Localization

## 1. Checkup BLE Permission Diagnostics

In `src/diting/camera_checkup.py::_collect_ble_devices`:

- After draining `BLEPoller.events()` up to the bounded timeout, resolve
  `perm = getattr(poller, "permission_state", "unknown")` if `perm == "unknown"`.
- Only when `not latest_devices`:
  - `denied` → `"BLE scan unavailable: Bluetooth permission denied — run 'diting setup' to grant Bluetooth access to diting-tianer.app"`
  - `incompatible` → `"BLE scan unavailable: helper missing ble-scan — rebuild or reinstall diting"`
  - `unavailable` → `"BLE scan unavailable: helper unavailable — run 'diting setup' or reinstall diting"`
  - `error` → `"BLE scan unavailable: Bluetooth powered off or helper exited with error"`
  - `unknown` → probe `auth = await asyncio.to_thread(_helper.bluetooth_authorization_status, binary)`; if `auth in ("denied", "restricted", "not_determined")`, return `f"BLE scan unavailable: Bluetooth permission {auth} — run 'diting setup' to grant Bluetooth access to diting-tianer.app"`.
- Keep JSON `errors` in stable English; translate them in `checkup_cmd.py::_localize_checkup_text()` for human output.

## 2. Scan Human Error Localization

In `src/diting/cli/sensors_cmd.py`:

- Offload `_helper.bluetooth_authorization_status(binary)` via
  `await asyncio.to_thread(...)` inside `_scan_ble()`.
- Add `_localize_scan_error(msg: str) -> str` used exclusively by
  `_print_scan_human()`. Exact catalog lookup runs first, followed by regex
  match for `BLE unavailable (Bluetooth permission: <state>) — run ...` so the
  permission state (`denied`, `restricted`, `not_determined`) is localized too.
- `--json` continues to serialize raw English `val["error"]`.

## 3. Bluetooth Permission in `session_meta` & `analyze`

- Helper function `_probe_bluetooth_permission(helper_path: str | None) -> str | None`:
  checks `helper_path` exists on disk and
  `_helper.has_bluetooth_authorization_subcommand(helper_path)` before invoking
  `_helper.bluetooth_authorization_status(helper_path)`. Maps `"authorized"` to
  `"granted"`, preserves `"denied"`, `"restricted"`, `"not_determined"`, and
  returns `None` on `"unknown"` or error so fake test paths and older helpers
  never emit spurious noise or spawn missing binaries.
- Wired into both `CaptureEngine` (`src/diting/capture.py`, when `a["ble"]`) and
  `DitingApp.__init__` (`src/diting/tui/app.py`, when `ble_helper_path is not None`).
- In `src/diting/analysis/render.py::_observability_lines`:
  - Extract a shared `_format_perm_status(val: str, zh: bool) -> str` helper for
    both `location` and `bluetooth`.
  - When `cov.permissions.get("bluetooth")` is set, append
    `bluetooth permission: <val>` (ZH: `蓝牙权限：<val>`).
  - When `signal == "ble"` and `n == 0` and
    `cov.permissions.get("bluetooth") in ("denied", "restricted", "not_determined")`,
    render `permission required` (ZH: `需要蓝牙权限`) instead of `none seen`.
