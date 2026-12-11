# Change: Round 2 Desktop Reliability, Sensing Accuracy, and i18n Hardening

## Why
Deep lifecycle, CI-flake, sensing, and i18n audits of `wifiscope` uncovered a deterministic Textual 8.2.5 `Animator` deadlock behind intermittent CI quit-timeout flakes, TUI/CLI resource and subprocess cleanup gaps, BLE/LAN/mDNS/gateway sensing bugs, and missing ZH catalog entries.

## What Changes
- **CI Flake & TUI/CLI Lifecycle**:
  - Fix `test_diting_app_quits_promptly_when_relay_flush_is_blackholed` Textual 80×24 vertical-overflow `Animator` deadlock (`size=(140, 50)`, settle mount via `await pilot.pause()`, `refresh_camera_enabled()` on stub, clean `flush_task` cancel/await).
  - Harden `DitingApp` (`_reload_companion`, `_companion_flush`, `_companion_camera_tick`, `_collect_insights`, `on_unmount`, `_consume_latency_events`, `_consume_mdns_events`, `_consume_lan_inventory_events`) so sinks close before replacement, camera stops off the UI thread, timers/pollers/loggers tear down independently without cascading failures, and worker cancellations always stop pollers.
  - Harden `BLEPoller._reader_loop` against stop-during-spawn subprocess leaks.
  - Fix CLI lifecycle leaks in `sensors_cmd.py` (`_scan_ble`, `_collect_latest`, `_run_stream` SIGTERM/SIGINT cancellation & logger close, `_run_calibrate` `aclosing`), `setup_cmd.py` (reap `/usr/bin/open` via `subprocess.run`), `analyze_cmd.py` (`pbcopy` 5s timeout), and `capture_cmd.py` (`--json` sensor errors via `_parse_sensors(..., raise_on_error=True)`, CJK-safe `pad_cells`, `tail -f` TOCTOU `OSError` retry).
- **BLE, Decoders, LAN, mDNS & Checkup Accuracy**:
  - Isolate unnamed BLE transition clusters by `(type, device_class)` so unnamed AirTags never collapse into unnamed iPhone/Mac clusters; add `Keychron`/`NuPhy`/`HHKB`/`MX Master`/`Mac Studio`/`Mac mini` device classes.
  - Fix decoders: `xiaomi.py` 128-bit `FCC0` UUID normalization, `eddystone.py` eTLM `0x01` abstain & `0x8000` temperature sentinel omission, `microsoft_cdp.py` `sanitize_text()` on Swift Pair model names, `bthome.py` extended standard object IDs (`0x04` pressure, `0x05` illuminance, etc.).
  - Speed up macOS LAN ICMP sweep ~3× via `/sbin/ping -c 1 -i 0.2 -W <ms>`, raise `_UPNP_FETCH_MAX_BYTES` to 65536, fix `mdns._name_pattern_vendor` to use `re.search(..., re.IGNORECASE)`, loop `reader.read()` to EOF/cap in `gateway_audit.py` and `camera_checkup.py`, add IPv6 ULA Fake-IP support and SOAPAction CR/LF sanitization, add `FEEC`/`FE65` trackers, and enforce word boundaries on HTTP camera banner needles.
- **i18n**:
  - Keep `troubleshoot --json` recommendations stable English under `DITING_LANG=zh` while translating in human output (plus `Tx Rate >= 100`), render `checkup` Fake-IP status even when `dns_latency_ms is None`, translate BLE finding labels via `t()`, and add 30 missing ZH catalog entries in `i18n.py`.

## Impact
- `src/diting/tui/app.py`, `src/diting/ble.py`, `src/diting/decoders/`, `src/diting/lan.py`, `src/diting/lan_probes.py`, `src/diting/mdns.py`, `src/diting/gateway_audit.py`, `src/diting/camera_checkup.py`, `src/diting/i18n.py`, `src/diting/cli/`.
- No `companion-protocol` wire contract changes.
