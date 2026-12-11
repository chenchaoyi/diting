# Proposal: Round 5 Desktop Decoders, CLI, Analysis & Relay Hardening

## Why
Round 5 deep audit of BLE vendor aliases/decoders, CLI exit-code & argument validation, `diting.analysis` malformed-input & anonymization safety, `CaptureEngine` teardown, calibration/familiarity/network edge cases, and Cloudflare Worker `relay/` uncovered concrete reliability, privacy, and protocol issues.

## What Changes
- Unify BLE vendor alias bucketing via `_short_vendor` in `_ble_vendors_line` and `_ble_event_vendor_label`, normalize punctuation in `_BLE_VENDOR_DISPLAY_NORM`, add common long SIG vendor aliases (`Bluetrum`, `Samsung`, `Jieli`, `Realtek`, `Espressif`, etc.), update `scripts/tui_snapshot.py`, and add Apple Find My `FD44` to `src/diting/ble.py`.
- Preserve `KeyboardInterrupt` exit code `130` across `scan`, `stream`, `calibrate`, and `capture tail -f`; reject non-positive `--duration` with exit `2`; route unknown `companion` actions through `_emit_cli_error` and reject extra `companion camera` args.
- Guard `analysis/aggregators.py` against `NaN`/`Infinity`, `bool`, and unhashable JSON types; redact `source_paths`/`header_path` under `--anonymize` and scrub `service_data_id` + `manufacturer_hex`.
- Wrap `CaptureEngine._setup()` + `_spawn_consumers()` in `try/finally: await self._teardown()` and close Wi-Fi/BLE poller async generators via `contextlib.aclosing`.
- Write `diting-baseline.json` atomically with `0o600`, add it to `.gitignore`, and allow `rssi_stddev == 0.0` in `EnvironmentMonitor._baseline_sigma`; harden `familiarity.py` and `network.py` against corrupt inputs.
- Harden `relay/src/`: return `403` from `authorizeExisting` on tombstoned `revoked_channels`, clear stale `channels.apns_token` when `push_devices` prunes, check bearer auth before reading request bodies, reject extra path segments (`parts.length > 4`), clamp negative `?since`, enforce `envelope.ch === channelId` + wrapper headroom in `ChannelHub`, and key/invalidate APNs JWT cache on `APNS_KEY_ID` and HTTP `403`.

## Impact
- Eliminates analysis crashes & PII leaks under `--anonymize`, prevents zombie capture pollers, protects companion channels on `relay/`, and eliminates live BLE vendor overflow findings.
