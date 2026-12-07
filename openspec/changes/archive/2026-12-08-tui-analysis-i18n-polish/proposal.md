# Proposal: TUI, Analysis, i18n & CLI Polish (`v2.2.4`)

## Why

The overnight deep audit of `diting` surfaced a coherent batch of user-visible TUI, offline analysis, localization, CLI flag plumbing, and CI runner-contention bugs that can all be verified deterministically without macOS TCC Location/Bluetooth prompts:

1. **Bonjour `by-host` selection/click/scroll mismatch**: `_bonjour_by_host_rows()` keys rows by normalized hostname while `_bonjour_ordered_keys()`, `_bonjour_lookup()`, `_bonjour_set_selected()`, and `_refresh_mdns_panel()` prune against per-service `_bonjour_row_key(d)`. Clicking rows silently drops and `↑`/`↓` never highlights or scrolls in `by-host` mode.
2. **`CompanionScreen` & Wi-Fi join async races and timer leaks**: Dismissing `CompanionScreen` mid-camera grant crashes `_refresh()` via `NoMatches` and can wedge `_camera_busy`; `_poll_presence()` lacks an in-flight guard; `action_repair()`/`action_unpair()` spawn untracked `asyncio.create_task` jobs; unpairing leaves `_companion_flush_timer` and `_camera_timer` ticking; `_render_associate_outcome()` forgets to clear `_app_joining_to` and refresh the open detail modal on `result.ok`.
3. **6 GHz (Wi-Fi 6E/7) misclassification**: `_band_bucket()` calls `band_label(r.channel)` before checking `r.channel_band`, misclassifying overlapping 6 GHz channels (1–14, 36–177) as `2.4G`/`5G`, mixing channel loads across bands, and showing wrong bands in `ConnectionPanel` and `_scan_line`.
4. **CJK terminal cell-width truncation/padding bugs**: Four TUI spots still use `len()`, `str.format`, or codepoint slicing (`_scan_line` redacted BSSID, `_bonjour_by_host_rows` folded services, `_help_content` labels, `_ble_section_header` divider fill).
5. **Offline `analyze` correctness bugs**: Missing/null `"type"` crashes `render.py` sorting; `SIGKILL`-truncated UTF-8 tail raises `UnicodeDecodeError` in `parse_jsonl()`; WAN `loss_burst` events pollute `distinct_router_ips` and can false-fire the stale-gateway heuristic; the timezone-mismatch heuristic has a dead/inverted `3500 <= (gap % 3600) <= 3600 - 100` clause; `analyze --since` drops pre-cutoff `session_meta` context.
6. **ZH i18n parity, `DITING_INSTALL_MIRROR=ghproxy`, CLI flag plumbing & CI macOS runner consolidation**: Missing ZH entries (`link`, `Confirm`, `LANProbeConsentScreen.BINDINGS`, 6 LAN camera checkup reasons + unavailable notes, `setup` labels), literal Markdown `**` in Rich `Text` strings, `fetch_latest_tag()` ignoring `DITING_INSTALL_MIRROR=ghproxy` before direct GitHub API calls, `stream` ignoring global `--ble-presence-gate`/`--notify` before the subcommand, `capture start` dropping `--scene`, and PR CI competing for 4 concurrent `macos-15` runners during GitHub arm64 capacity crunches.

## What Changes

- **TUI (`src/diting/tui/app.py`, `src/diting/tui/scoring.py`)**:
  - Share host-grouping logic between `_bonjour_by_host_rows()` and Bonjour selection/lookup/pruning when `_bonjour_sort_mode == "by-host"`, and clear `_bonjour_selected_key` on `s` sort toggle.
  - Harden `CompanionScreen` (`_presence_inflight`, `try/finally` `_camera_busy`, `is_mounted`/`NoMatches` guards, `app.run_worker` for channel delete), stop companion timers when `_reload_companion()` yields `sink is None`, and clear `_app_joining_to` + sync detail modal on successful Wi-Fi join.
  - Check `channel_band` before `band_label(channel)` in `_band_bucket()`, scope `_channel_load()` by band when known, support 6 GHz PSC channels in `_recommended_channel()`, and use `_band_bucket()` in `ConnectionPanel` and `_scan_line()`.
  - Fix the four CJK cell-width alignment spots with `fit_cells(..., ellipsis=True)`, `pad_cells()`, and `cell_len()`.
- **Analysis (`src/diting/analysis/`)**:
  - Use `errors="replace"` in `parse_jsonl()`.
  - Normalize missing/null/non-string event `"type"` to `"unknown"` in `counts_by_type`.
  - Guard `distinct_router_ips` on `loss_burst` with `target == "router"`, track `router_loss_burst_count` on `Report`, and gate heuristic 6c on router loss bursts.
  - Remove the broken `3500 <= (gap % 3600) <= 3600 - 100` check from the timezone-jump heuristic.
  - Carry forward the latest pre-cutoff `session_meta` when `analyze --since` trims older events.
- **i18n, CLI, Updater & CI (`src/diting/i18n.py`, `src/diting/cli/`, `src/diting/sessions.py`, `src/diting/update.py`, `.github/workflows/test.yml`, `pyproject.toml`)**:
  - Complete ZH parity for `link`, `Confirm`, `LANProbeConsentScreen.BINDINGS`, checkup LAN camera reasons/unavailable notes, and `setup` permission labels; strip literal `**` from Rich `Text` translations.
  - Honor `DITING_INSTALL_MIRROR=ghproxy` before hitting `api.github.com` in `fetch_latest_tag()`.
  - Plumb global `--ble-presence-gate`/`--notify` into `diting stream` and `--scene` into `diting capture start` → `SessionStore.build_argv()`.
  - Consolidate PR macOS CI (`helper-build` + Python 3.11/3.12/3.13 pytest + TUI regression) onto a single `macos-15` runner in `.github/workflows/test.yml` to cut runner-queue starvation by 4×.
  - Bump package version to `2.2.4` in `pyproject.toml` and `uv.lock`.

## Capabilities

### Modified Capabilities
- `tui-shell`: Bonjour `by-host` selection/inspect parity, `CompanionScreen` & join lifecycle hardening, 6 GHz band bucketing/load/display, and CJK cell-width alignment.
- `analyze`: Truncated-UTF-8 tolerance, null-type safety, router-scoped stale-gateway heuristic, accurate exact-hour timezone heuristic, and `--since` `session_meta` carry-forward.
- `i18n`: Complete ZH catalog coverage for filter tokens, consent modal bindings, checkup camera reasons/errors, setup labels, and Rich `Text` plain-text rendering.
- `cli`: Global `--ble-presence-gate`/`--notify` forwarding for `stream` and `--scene` forwarding for `capture start`.
- `installation`: `DITING_INSTALL_MIRROR=ghproxy` fast-path in `fetch_latest_tag()` and single-runner macOS PR CI consolidation.

## Impact

- Pure Python + workflow changes only; `helper/Sources/` Swift code and `companion-protocol` are untouched.
- Fully testable via `make check` without interactive TCC prompts.
