# Proposal: CI/release reliability and core runtime hardening

## Why

A deep cross-subsystem audit of `diting` (`v2.2.3`) uncovered critical reliability,
safety, and CI/release bottlenecks:

1. **Release workflow double-queueing & slow serial verify**: `release.yml`
   acquires two sequential `macos-15` runners (`verify` then `build`), runs
   Linux-capable checks (`ruff`, `check-design.sh`, `relay`) on macOS, runs
   `pytest` serially without `DITING_LANG=zh`, and lacks `timeout-minutes` and
   SwiftPM caching — causing repeated 15-minute runner acquisition timeouts.
   `test.yml` also allocates an extra `macos-15` runner for `regression`.
   `install.sh` uses a hard `--max-time 20` on ~30 MB tarball downloads.
2. **CLI safety & contract bugs**: `diting companion unpair --help` / `pair --help`
   execute destructive actions instead of printing help, and `--relay=` deletes
   the live remote channel before validating the URL; `SessionStore.pid_alive()`
   / `stop()` lack `pid > 0` guards (corrupted `pid=-1` can `SIGTERM` all user
   processes); `diting setup --json` exits `0` even when `ready: false`;
   `diting capture start` exits `0` on invalid `--sensors`/`--duration` and
   `capture tail -f` stalls after log rotation; `diting replay --speed 0`
   errors despite `--help` documenting `0`, and `diting troubleshoot` reports
   `OK` on 0-event logs and `"Live radio link looks healthy"` under `WARN`.
3. **Runtime crashes, UI freezes & detection bugs**:
   - `EventLogger` crashes with `ValueError: I/O operation on closed file` after
     a transient `OSError` during log rotation.
   - `WiFiPoller._connection_loop()` calls blocking `get_connection()` on the
     asyncio UI thread and `_get_default_router()` omits `iface.interfaceName()`.
   - Six helper invocations bypass `_helper_argv()` (breaking Rosetta 2 TCC),
     helper JSON parsers miss `isinstance(..., dict)` / `_or_none_zero` guards,
     and `CamStream.close()` leaks `stdout`.
   - `ThreatEngine` misses Wi-Fi roam `security_downgrade` (no `security` on
     `RoamEvent`), re-fires `follows_you` every 5 min forever (ignoring
     `stable_id` and leaking `_last_fired`), and `CaptureEngine` hardcodes
     `previous_ssid=None, previous_bssid=None` on `network_change` + retains
     stale connection on disassociation.
   - `CompanionSink` lacks `mark_unpaired()` (desktop keeps uploading after WS
     unpair) and has a cross-thread `seq` enqueue race; `CameraSessionDriver`
     wedges active on helper EOF/crash; `ws_client` drops fragmented frames and
     bare `401`/`403` status lines; `relay/src/index.js` has a concurrent TOFU
     500 race and resurrects deleted channels after unpair.
   - `FamiliarityStore._prune()` evicts `trusted=True` / active `muted_until`
     entries at 5,000 cap; `LANInventoryPoller` flaps on multi-IP MACs, keeps
     cross-subnet hosts on network switch, wipes hostnames on rDNS timeout, and
     hangs on `stop()` (like `LatencyPoller`); `BonjourPoller` leaks `Zeroconf`
     on early stop/cancel and drops probe tasks; `probe_ssdp` busy-spins on
     `OSError` and UPnP fetch lacks a total deadline; `EnvironmentMonitor`
     misses cross-cadence co-located RF-stir fusion.

## What Changes

- Split `release.yml` into fast `ubuntu-latest` `verify-linux` + single `macos-15`
  `build` (parallel EN+ZH pytest, TUI regression, SwiftPM cache, `timeout-minutes: 30`),
  fold `test.yml` `regression` into `pytest (3.11)`, and harden `install.sh`
  tarball download timeouts and step reporting.
- Fix CLI safety/contracts in `companion_cmd.py`, `sessions.py`, `setup_cmd.py`,
  `capture_cmd.py`, `replay_cmd.py`, `troubleshoot_cmd.py`, and `sensors_cmd.py`.
- Harden `event_log.py`, `poller.py`, `macos_backend.py`, `_helper.py`, `ble.py`,
  `_watchdog.py`, `threats.py`, `capture.py`, `environment.py`, `familiarity.py`,
  `lan.py`, `lan_probes.py`, `latency.py`, `mdns.py`, `companion/{sink,runtime,camera,ws_client}.py`,
  and `relay/src/index.js` + `relay/migrations/0005_revoked_channels.sql`.

## Surfaces

- **Desktop (Python CLI / Pollers / Companion / Install)**: `src/diting/`, `install.sh`, `.github/workflows/`. No Swift helper source changes.
- **Relay (CF Worker)**: `relay/src/index.js`, `relay/migrations/0005_revoked_channels.sql`, `relay/test/relay.test.js` (requires manual `cd relay && npm run migrate:remote && npm run deploy` by maintainer when deploying relay).
- **Mobile (`diting-mobile`)**: No wire-contract changes; `companion-protocol` unchanged.

## Non-goals

- Modifying `helper/Sources/` Swift code (preserves existing helper ad-hoc CDHash).
- Deploying `relay/` to production automatically (manual maintainer step per `AGENTS.md`).
