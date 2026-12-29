# Design: UX Resilience, Responsive TUI & CLI Polish

## Key Decisions
1. **`checkup` `"unavailable"` verdict**: Compute `all_failed` inside `run_room_checkup()` (matching the CLI's exit-1 condition) so `CheckupReport.verdict` is `"unavailable"` (not `"clear"`) whenever zero sensors returned data and `errors` is non-empty. Human rendering prints `UNAVAILABLE` / `不可用` and suppresses the false reassurance `"No networked cameras..."` line.
2. **Two-step confirmation in `CompanionScreen`**: Pressing `u` (unpair) or `r` (re-pair) arms a 5-second pending confirmation state reflected in the footer (`Press u again to confirm unpair · any other key cancels`). Any other key cancels the armed state without executing the destructive action. Under `DITING_COMPANION=0`, presence renders `"↔ companion muted (--no-companion)"` instead of staying stuck on `"checking…"`. Relay validation errors render in a dedicated `_error_status` slot instead of overwriting `_camera_status`.
3. **View-scoped `s Sort` & responsive `GroupedFooter`**: `DitingApp.check_action` disables `cycle_sort` on `ble` and `lan`, and `GroupedFooter` hides `s Sort` when `view_mode not in ("wifi", "mdns")`. On narrow viewports (`width < 126`), `GroupedFooter` switches to compact spacing (`│` separators and single-space key gaps) so right-hand info bindings stay visible.
4. **Detail modal navigation hints**: All four detail modals surface `↑/↓ prev/next · PgUp/PgDn scroll` alongside `Esc / i to close` in both EN and ZH catalogs. `LANProbeConsentScreen` binds `n` to cancel alongside `escape`/`q`.
5. **Wi-Fi join & re-roam resilience**: Extend `(joining…)` UI deadline from 10 s to 90 s (matching the helper timeout), show an immediate `Joining {ssid}…` toast, and guard with `exclusive=True` so duplicate confirms cannot spawn concurrent helper processes. Guard `action_reroam` against concurrent re-entry.
6. **CLI & CJK rendering fixes**:
   - `checkup`: use `_pop_arg_value` for `--duration` and reject flag-like values starting with `-`.
   - `calibrate`: parse `--duration` via `_parse_duration_seconds` (supporting `Ns`/`Nm`/`Nh` as well as bare integers).
   - `_parse_sensors`: reject empty-after-splitting inputs (e.g. `",,,"`).
   - `troubleshoot`: map snake_case check IDs to readable EN/ZH labels in human output while keeping JSON `checks[].name` stable; align live SNR recommendation threshold with `< 18 dB` and add a recommendation for the `18..24 dB` warn band.
   - `setup`: exit `130` on `KeyboardInterrupt`.
   - `capabilities`: report `"output": "json-object"` for `companion`, `capture`, `setup`, and `update`.
   - `analysis/render.py`: use `pad_cells` / `fit_cells` in `_render_day_x_hour`, `_render_per_network`, and `_render_top_contributors` so CJK labels align cleanly.
7. **Camera subprocess EOF cleanup**: In `CameraSessionDriver._run_pump`, also trigger cleanup when the underlying subprocess (`getattr(stream, "_proc", None)`) has exited (`poll() is not None`), while keeping synthetic in-memory test iterators intact.
