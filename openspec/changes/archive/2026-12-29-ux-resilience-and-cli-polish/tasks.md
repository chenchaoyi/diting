# Tasks

- [x] Update `camera_checkup.py` and `cli/checkup_cmd.py` to emit `verdict = "unavailable"` when all requested sensors fail and reject missing/flag-like `--duration` values
- [x] Update `cli/sensors_cmd.py`, `cli/troubleshoot_cmd.py`, `cli/setup_cmd.py`, `cli/registry.py`, and `analysis/render.py` for duration/sensor parsing, human check labels, Ctrl+C exit 130, capabilities metadata, and CJK cell alignment
- [x] Update `tui/panels.py`, `tui/info_modals.py`, `tui/detail_modals.py`, `tui/app.py`, and `i18n.py` for view-scoped `s Sort`, compact narrow footer, detail modal nav hints, `CompanionScreen` double-press confirm & `--no-companion` presence, `LANProbeConsentScreen` `n` cancel, Wi-Fi join 90s/exclusive guard, re-roam guard, and ZH terminology parity
- [x] Update `companion/camera.py` to clean up `_active` when a real `camstream` subprocess exits after emitting frames
- [x] Update `tests/TESTING.md` & `docs/zh/TESTING.md`, add regression tests in `tests/test_ux_resilience_wave4.py`, and verify `make check` passes
