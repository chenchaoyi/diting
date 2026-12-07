# Design: TUI, Analysis, i18n & CLI Polish (`v2.2.4`)

## Context

All changes are surgical, backwards-compatible refinements to existing modules with zero wire-format or Swift helper binary changes.

## Decisions

### 1. Bonjour `by-host` shared grouping
- Extract `_bonjour_group_hosts(devices) -> list[tuple[str, list]]` returning `(host_key, members)` sorted newest-host-first, using the exact same host-key normalization as `_bonjour_by_host_rows()`.
- `_bonjour_by_host_rows()` iterates `_bonjour_group_hosts(devices)`.
- In `WiFiScopeApp`, `_bonjour_ordered_keys()` returns `[host for host, _ in _bonjour_group_hosts(self._latest_mdns)]` when `_bonjour_sort_mode == "by-host"`, else `[_bonjour_row_key(d) for d in self._latest_mdns]`.
- `_bonjour_lookup(key)` resolves the freshest member (`max(members, key=lambda d: d.last_seen)`) when in `"by-host"` mode.
- `_refresh_mdns_panel()` prunes `_bonjour_selected_key` against `set(self._bonjour_ordered_keys())`, and `action_cycle_sort()` resets `self._bonjour_selected_key = None` on mode toggle.

### 2. `CompanionScreen`, timer cleanup & Wi-Fi join modal sync
- `CompanionScreen` tracks `_presence_inflight: bool` and skips overlapping polls or unmounted renders; `action_toggle_camera()` resets `_camera_busy = False` in `finally` and guards `_refresh()` with `is_mounted`; `action_repair()`/`action_unpair()` schedule `delete_remote_channel` via `self.app.run_worker(...)`.
- `_reload_companion()` stops and clears `_companion_flush_timer` and `_camera_timer` when `sink is None`.
- `_render_associate_outcome()` sets `self._app_joining_to = None` and calls `self._sync_open_detail_modal()` on `result.ok`.

### 3. 6 GHz band bucketing & channel load
- `_band_bucket(r)` maps explicit `r.channel_band` (`"6 GHz"` / `"6G"` -> `"6G"`, `"5 GHz"` / `"5G"` -> `"5G"`, `"2.4 GHz"` / `"2.4G"` -> `"2.4G"`) before falling back to `band_label(r.channel)`.
- `_channel_load(..., band: str | None = None)` filters by matching `_band_bucket(r)` when `band` is supplied (still matching entries with `_band_bucket(r) is None` to preserve bandless fixture compatibility).
- `_recommended_channel()` adds standard 6 GHz PSC candidate channels (`[5, 21, 37, 53, 69, 85, 101, 117, 133, 149, 165, 181, 197, 213]`) when `band == "6G"`.

### 4. Analysis safety & `--since` context preservation
- `parse_jsonl()` decodes with `errors="replace"` so a partial multi-byte UTF-8 sequence at EOF is skipped cleanly instead of raising `UnicodeDecodeError`.
- `counts_by_type` coerces missing/null/non-str `"type"` to `"unknown"`.
- `loss_burst` records only add `target_ip` to `distinct_router_ips` when `ev.get("target") in ("router", None)` and increment `router_loss_burst_count` on `Report` (separate from total `loss_burst_count`) so WAN-only loss bursts cannot trigger heuristic 6c.
- Heuristic 2 removes the broken `3500 <= (gap % 3600) <= 3600 - 100` branch and relies on the exact `1..23` hour ±5s loop.
- `filter_since()` keeps existing strict behavior for direct callers (preserving existing unit tests), while adding an opt-in `preserve_session_meta: bool = False` parameter enabled by `analyze_cmd.py` (which carries forward the latest pre-cutoff `session_meta` when none exists inside the window, preserving scene, coverage, and LLM priors without polluting event timestamps). Wait: keeping `session_meta` pre-cutoff would shift `span_start` if its `ts` is old! Instead, in `analyze_cmd.py` (or `filter_since(..., preserve_session_meta=True)`), we can carry forward the latest pre-cutoff `session_meta` with its `ts` clamped/omitted or only when `preserve_session_meta=True` and exclude carried-forward meta from `span_start`? Even simpler and cleaner: clamp the carried-forward copy's `"ts"` to the cutoff (or omit `"ts"` — wait: `aggregators.py` handles `ts is None` cleanly for `session_meta`! Let's double check `aggregators.py`!). If we strip `"ts"` on a synthetic carried-forward `session_meta` copy (or keep a `_carried_forward: True` flag), `aggregators.py` still extracts `scene`, `scene_source`, and `coverage` from `session_meta` without stretching `span_start` backwards or adding an out-of-window hour bucket! That's super clean.

### 5. CLI, updater & CI macOS consolidation
- `fetch_latest_tag()` reads `DITING_INSTALL_MIRROR` first; when set to `"ghproxy"`, skips direct `LATEST_API_URL` and queries mirror redirect candidates directly.
- `cli/main.py` extracts `--ble-presence-gate` and `--notify` when no subcommand is present OR when the subcommand is `"stream"`, forwarding them to `_dispatch_stream()`.
- `cli/capture_cmd.py` accepts `scene_cli` from `_dispatch_capture()` (and also `--scene` after `capture start`) and passes it into `SessionStore.start(..., scene=scene)` → `build_argv()` (`["--scene", scene]` before `"stream"`).
- `.github/workflows/test.yml` consolidates `helper-build` + Python 3.11 (EN, ZH, TUI regression) + Python 3.12 (EN) + Python 3.13 (EN) into a single `macos-tests` job on `macos-15`, cutting macOS runner acquisition requests per PR from 4 to 1.
