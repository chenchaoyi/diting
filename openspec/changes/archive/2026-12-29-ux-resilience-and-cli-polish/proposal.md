# Proposal: UX Resilience, Responsive TUI & CLI Polish

## Why
A full-codebase UX, DX, and edge-case audit on `v2.3.3` surfaced several high-impact user-facing gaps:
1. **Safety false-negative in `diting checkup`**: when every requested sensor fails, `run_room_checkup()` still sets `verdict = "clear"` and prints `"No networked cameras or suspicious spy-camera APs detected."` right before exiting 1.
2. **TUI ergonomics & destructive affordances**: `GroupedFooter` advertises `s Sort` on BLE and LAN views (where it silently mutates Wi-Fi sort) and overflows narrow (<130 col) terminals; detail modals hijack `↑`/`↓` for row stepping without advertising `↑/↓ prev/next · PgUp/PgDn scroll` in their footers; `CompanionScreen` executes destructive `u` (unpair) and `r` (re-pair) on a single stray keystroke without confirmation, leaves `--no-companion` presence stuck on `"checking…"`, and writes invalid relay errors onto the camera status line; `LANProbeConsentScreen` omits the `n` cancel binding; Wi-Fi join `(joining…)` expires after 10 s against a 90 s helper timeout and lacks concurrency guarding; `action_reroam` lacks a re-entrancy guard; `HelpScreen` lists only legacy subcommands.
3. **CLI & analysis polish**: `checkup --duration` consumes adjacent flags when given no value; `calibrate --duration` rejects `Ns`/`Nm` durations; `_parse_sensors(",,,")` silently falls back instead of failing with usage code 2; `troubleshoot` prints raw snake_case check names in EN and has an SNR 18 vs 20 dB threshold mismatch; `setup` exits 1 instead of 130 on Ctrl+C; `capabilities --json` marks JSON-capable commands (`companion`, `capture`, `setup`, `update`) as `"output": "text"`; `analysis/render.py` uses raw string padding instead of `pad_cells`, misaligning CJK labels; `i18n.py` translates `stirring` as `抖动` (colliding with `Jitter`) and references `make helper` in end-user strings.
4. **Remote camera EOF cleanup**: `CameraSessionDriver._run_pump` leaves `_active = True` when a real `camstream` subprocess exits unexpectedly after emitting at least one frame.

## Surfaces
- **Desktop Python (`src/diting/`)**: `camera_checkup.py`, `cli/{checkup_cmd,sensors_cmd,troubleshoot_cmd,setup_cmd,registry}.py`, `analysis/render.py`, `companion/camera.py`, `i18n.py`, `tui/{app,panels,info_modals,detail_modals}.py`.
- **Helper (`helper/`)**: No wire/CLI changes in this change (Swift hardening shipped in Wave 3).
- **Relay (`relay/`)**: No changes.
- **Mobile (`diting-mobile`)**: No wire contract changes.

## Non-goals
- Changing existing JSON field names or breaking `companion-protocol` v3 compatibility.
- Altering `diting checkup` exit codes (`0` when at least one sensor ran, `1` when all sensors failed, `2` on usage error).
