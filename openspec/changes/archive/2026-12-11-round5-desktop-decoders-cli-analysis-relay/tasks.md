## 1. BLE Vendor Aliases, FD44 & CLI Hardening
- [x] Unify BLE vendor alias bucketing and add long SIG aliases + `FD44` Find My detection
- [x] Preserve `KeyboardInterrupt` exit code `130`, validate `--duration > 0`, and harden `companion` CLI error handling

## 2. Analysis, Capture, Calibration & Store Safety
- [x] Guard `analysis/aggregators.py` against `NaN`/`Inf`/`bool`/unhashable inputs and fix `--anonymize` leaks in `render.py`/`anonymize.py`
- [x] Ensure `CaptureEngine.run` teardown and `aclosing` poller cleanup; write `diting-baseline.json` `0600` atomically and allow `0.0` stddev; harden `familiarity.py` and `network.py`

## 3. Relay Hardening & Tests
- [x] Harden `relay/src/index.js`, `channel_hub.js`, and `apns.js` (`revoked_channels` 403 on GET, stale `apns_token` cleanup, auth-before-body, WS `ch` validation + headroom, APNs JWT key/403 invalidation)
- [x] Update `tests/TESTING.md`, `docs/zh/TESTING.md`, `relay/test/relay.test.js`, and add `tests/test_round5_decoders_cli_analysis_relay.py`
