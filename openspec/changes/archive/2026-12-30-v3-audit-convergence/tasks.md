# Tasks

- [x] 1. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with the v3 self-audit regression & class-wide guard matrix, and fix `DITING_OUTAGE_LOG` isolation in `tests/conftest.py`.
- [x] 2. Fix Companion v4 control dispatch outside `CameraSessionDriver._lock`, wire `on_checkup_run` + immediate ack/snapshot flush + `LanSnapshotThrottle.force_next()` + thread-safe `LANInventoryPoller.force_now()` + `CaptureEngine.reconcile_companion()` + change-driven `desktop_status` heartbeats across `camera.py`, `runtime.py`, `lan_bridge.py`, `lan.py`, `capture.py`, `daemon.py`, and `tui/app.py`.
- [x] 3. Fix dynamic daemon `--scene` persistence, TCC-redacted `_resolve_scene_at_startup` classification, `fcntl.flock` daemon locking & `install_launch_agent` handoff, cross-process `FamiliarityStore.flush()` merge, interval-union `OutageTracker`/`summarize_outages`, CIDR-aware fail-closed `lan_actions.py` / `LANDetailScreen`, finite CLI flag validation, and EN/ZH localization parity.
- [x] 4. Fix `HelperAppDelegate` multi-open TCC re-entry & generation timer, `MenuBarController` stopped-daemon stale state & CLI discovery, `setup_cmd.py` `-n --setup` launch, `install.sh` post-update daemon/Menu Bar restart, and `helper/build.sh` + `release.yml` `Info.plist` digest tracking; rebuild `make helper`.
- [x] 5. Add targeted + class-wide regression tests (`tests/test_v3_audit_convergence.py`), verify mutation sanity, and pass full `make check` + `make sync-mobile-check`.

