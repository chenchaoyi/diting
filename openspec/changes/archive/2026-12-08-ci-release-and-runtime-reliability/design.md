# Design: CI/release reliability and core runtime hardening

## 1. CI, Release & Installer
- `.github/workflows/release.yml`:
  - `verify-linux` (`ubuntu-latest`, `timeout-minutes: 10`): tag-vs-pyproject check,
    `ruff`, `./scripts/check-design.sh`, `relay` vitest (with npm cache).
  - `build` (`macos-15`, `timeout-minutes: 30`): single macOS runner builds
    universal2 Swift helper (with SHA-pinned `actions/cache`), installs Python 3.11,
    runs `pytest -n auto --dist load` (EN + `DITING_LANG=zh`) + `tui_snapshot.py
    --mode regression --check`, packages arm64 + x86_64 tarballs, and uploads
    tarballs + `SHASUMS256.txt` only after `verify-linux` is green (via `needs:
    verify-linux` on a tiny `publish` job, OR `needs: verify-linux` on `build`
    since `verify-linux` finishes in ~30s on `ubuntu-latest`! Putting `needs:
    verify-linux` on `build` means a broken tag/lint never even wastes a
    `macos-15` runner, and `verify-linux` takes only ~30s!).
- `.github/workflows/test.yml`:
  - Fold `tui_snapshot.py --mode regression --check` into the `pytest` `3.11`
    matrix job so PRs use 1 fewer scarce `macos-15` runner with zero coverage loss.
- `install.sh`:
  - Use `--connect-timeout 10 --speed-limit 10240 --speed-time 15 --max-time 180`
    for `tarball` downloads, and print `[3/7] Download ... OK` only after
    `download_with_fallback` succeeds.

## 2. CLI Safety & Contracts
- `companion_cmd.py`: check `"-h" in argv or "--help" in argv` before action
  dispatch; strictly parse `--relay`, reject unknown options with exit 2, and
  call `PairingState.generate(relay)` *before* `delete_remote_channel(existing)`.
- `sessions.py`: require `isinstance(pid, int) and not isinstance(pid, bool) and pid > 0`
  in `pid_alive()` and `stop()`.
- `setup_cmd.py`: return `sys.exit(0 if _perm.is_ready(state) else 1)` in `--json`
  mode (matching `capabilities` / `registry.py`).
- `capture_cmd.py`: validate `--sensors`, `--duration`, and `--out` parent
  before spawning; reset `pos = 0` on truncation/inode change in `_follow_capture`
  and read binary chunks up to last `b"\n"`.
- `replay_cmd.py` & `troubleshoot_cmd.py`: accept `--speed 0`, reject non-finite
  values, guard dangling symlinks in `stat()`, `.expanduser()` paths; return
  insufficient-telemetry `warn` on 0-event logs and avoid `"Live radio link looks
  healthy"` when verdict is not `"ok"`.
- `sensors_cmd.py`: omit contradictory `Max Link` row in human `diting status`
  when `tx_rate_mbps > max_link_speed_mbps` (keep `max_link_speed_mbps` in `--json`).

## 3. Core Runtime, Sensing, Companion & Relay
- `event_log.py`: clear `self._sink = None` before reopening on rotation, catch
  `(OSError, ValueError)` on flush/close, and lazily reopen on next write.
- `poller.py` & `macos_backend.py`: run `get_connection` via `run_daemon` in
  `WiFiPoller._connection_loop()`; pass `iface.interfaceName()` into
  `_get_default_router(iface.interfaceName())`.
- `_helper.py`, `ble.py`, `_watchdog.py`: route all helper invocations through
  `_helper_argv()`; validate `isinstance(..., dict)` and reject `bool`/junk in
  `_or_none_zero()`; close `self._proc.stdout` in `CamStream.close()`.
- `threats.py`, `event_log.py`, `poller.py`, `capture.py`, `tui/app.py`:
  - Add optional `security: str | None = None` to `RoamEvent` / `emit_roam()`.
  - Key `follows_you` on `stable_id or identifier`, fire only when `self._epoch in epochs`
    and epoch count exceeds last-alerted count, and prune `_last_fired`.
  - Track `(gw, ssid, bssid)` in `CaptureEngine._latency_consumer` and clear
    `_latest_connection = None` on disassociation in `_wifi_consumer`.
- `environment.py`: include co-located APs with `last_event_at` within
  `self._spike_window` when fusing to `confidence="high"`.
- `familiarity.py`: exempt `trusted=True` and unexpired `muted_until` entries
  from the `_MAX_ENTITIES` LRU cap in `_prune()`.
- `lan.py`, `latency.py`, `lan_probes.py`, `mdns.py`:
  - Push `_STOP` sentinel to `_queue` in `LANInventoryPoller.stop()` and
    `LatencyPoller.stop()`.
  - Deduplicate ARP triples per MAC, reset non-self state on subnet/router change,
    and preserve `existing.hostname` when rDNS returns `None`.
  - Break out of `probe_ssdp()` on `OSError`; enforce a monotonic total deadline
    in `_fetch_upnp_location_sync()`.
  - Guard `BonjourPoller._start_browser` inside `try...finally` and track/cancel
    active probe tasks in `self._probe_tasks`.
- `companion/{sink,runtime,camera,ws_client}.py` & `relay/`:
  - Add `CompanionSink.mark_unpaired()` + unified `threading.Lock` over
    `next_seq()` + `seal_event()` + `enqueue()`.
  - Add `finally:` cleanup in `CameraSessionDriver._run_pump()`.
  - Reassemble fragmented RFC 6455 text frames and parse bare HTTP status codes
    in `ws_client.py`.
  - Use `INSERT ... ON CONFLICT(channel) DO NOTHING` + `revoked_channels`
    tombstone table (`0005_revoked_channels.sql`, fail-soft before migration) in
    `relay/src/index.js`.
