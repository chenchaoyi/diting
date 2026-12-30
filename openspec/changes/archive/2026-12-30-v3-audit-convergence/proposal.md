# Proposal: v3 Self-Audit Convergence Across Desktop Daemon, Menu Bar, TUI & Companion v4

## Why

Adversarial end-to-end self-inspection across all six `diting` v3 surfaces surfaced concrete runtime, reliability, and cross-process coexistence defects:
1. **Companion v4 Remote Control Dead Path & Lock Contention**: `CameraSessionDriver._handle` only dispatched `FEEDBACK_COMMANDS` (`familiarity.trust`, `alert.mute`) and silently dropped all five v4 `CONTROL_COMMANDS` (`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, `lan.port_scan`) while holding `self._lock` (which also guards live camera frame pumping); neither `CaptureEngine` nor `DitingApp` wired `on_checkup_run`, `LanSnapshotThrottle` suppressed immediate `lan.refresh` / `device.alias` snapshots, and `LANInventoryPoller.force_now()` mutated `asyncio.Event` off-loop.
2. **Companion Hot-Reload & Heartbeat Flood**: Pairing or re-pairing while `diting daemon` was running left `CaptureEngine` permanently dark until manual restart, while unconditional 30s `desktop_status` heartbeats emitted 2,880 identical D1 envelopes/day instead of change-driven + 300s steady-state heartbeats (plus graceful `online: false` on daemon shutdown).
3. **Daemon Lifecycle, Scene Auto-Detection & Split-Brain State**: `diting daemon install/start` baked a startup `--scene` flag into `dev.ccy.diting.daemon.plist`, `_resolve_scene_at_startup` skipped `gateway_mac` / `WPA2 Enterprise` auto-detection under TCC-redacted `ssid=None`, `install_launch_agent` did not stop an unmanaged detached daemon before `launchctl bootstrap` (triggering a `KeepAlive` respawn loop), `FamiliarityStore.flush()` risked cross-process overwrite races between TUI and daemon, and `OutageTracker`/`summarize_outages` double-counted overlapping `wifi`/`router`/`wan` intervals.
4. **Menu Bar & Onboarding Re-Entry**: Re-opening `diting.app` "Permissions Setup…" hung at Step `1/3` once Location authorization was already settled, `MenuBarController` rendered stale radio/companion telemetry when the daemon was stopped, `_ensure_helper_ready` omitted `-n --args --setup` when Menu Bar was already running, and `LANDetailScreen` fell back to `self._allowed_subnet or ip` instead of failing closed.

## What Changes

- Dispatch `FEEDBACK_COMMANDS | CONTROL_COMMANDS` outside `CameraSessionDriver._lock`, wire `on_checkup_run` (returning schema-validated `checkup_result`) in both `CaptureEngine` and `DitingApp`, flush acks/results immediately, add `LanSnapshotThrottle.force_next()` + thread-safe `LANInventoryPoller.force_now()` + lazy TUI LAN poller start, and hot-reload `CompanionSink` inside `CaptureEngine` on `diting-companion.json` pair/re-pair/unpair.
- Deduplicate `desktop_status` heartbeats (emit immediately on meaningful state changes and `online: false` on shutdown; steady-state refresh every 300s) and publish `desktop_status` from interactive TUI when no external daemon is active.
- Keep `dev.ccy.diting.daemon.plist` scene-dynamic unless `--scene` was explicitly passed, allow `_resolve_scene_at_startup` `gateway_mac` & `WPA2 Enterprise` classification under TCC-redacted `ssid=None`, hold `fcntl.flock` on `daemon.lock`, stop detached daemons before `launchctl bootstrap`, rotate `daemon.{out,err}.log`, and restart active daemon/Menu Bar in `install.sh`.
- Add cross-process advisory locking + on-disk merge in `FamiliarityStore.flush()`, interval-union downtime accounting + disassociation cleanup in `OutageTracker`/`summarize_outages`, CIDR-aware fail-closed subnet validation in `lan_actions.py` / `LANDetailScreen`, finite CLI duration/days guards, ZH localization fixes, and `tests/conftest.py` `DITING_OUTAGE_LOG` isolation.
- Fix `HelperAppDelegate` multi-open TCC re-entry & generation-guarded auto-close timer, clear stale Menu Bar telemetry when daemon is stopped, delegate `_ensure_helper_ready` bundle launch to `permission.open_bundle`, and track `Info.plist` digest in `helper/build.sh` + `.github/workflows/release.yml`.

## Surfaces

- **CLI**: Dynamic scene resolution for `diting daemon install/start` and redacted-SSID `WPA2 Enterprise` networks; accurate `diting daemon status` when stopped vs redacted-associated; finite `--days` / `--duration` validation; ZH localization parity.
- **TUI**: End-to-end v4 remote control (`checkup.run`, lazy `lan.refresh`, `device.alias`), non- daemon `desktop_status` heartbeats, cross-process `FamiliarityStore` merge safety, fail-closed CIDR-aware `LANDetailScreen` port scan, and `-n --args --setup` onboarding launch when Menu Bar is active.
- **Daemon**: `fcntl.flock` `daemon.lock`, clean handoff from detached daemon to `launchd`, live `diting-companion.json` hot-reload, change-driven + 300s `desktop_status` heartbeats + shutdown `online: false`, supervised `_status_publisher`, and bounded `0600` log rotation.
- **Menu Bar**: Reusable `Permissions Setup…` window on repeated opens, zero stale telemetry when daemon is stopped, direct `diting-companion.json` ground truth, expanded CLI path discovery, and localized Terminal `.command` prompts.
- **Relay**: Unchanged code — D1 durable envelope write volume drops ~10x (`2,880/day` → `~288/day` steady-state) via smart `desktop_status` deduplication.
- **Mobile**: Paired with sibling `diting-mobile` fixes so all 5 v4 remote control commands, `checkup_result`, `command_ack`, and `desktop_status` round-trip end-to-end without `report.jsonl` eviction.

## Non-goals

- No changes to the v4 wire schema (`src/diting/companion/protocol/`) or Cloudflare Worker routes.
