# Tasks: Swift Helper & Cloudflare Relay Hardening (Wave 11)

- [x] Harden `relay/src/index.js`, `relay/src/channel_hub.js`, `relay/src/apns.js`, and `relay/src/auth.js` (atomic revoked-safe bind & unpair batch, streaming `readJsonWithLimit`, 16-device lowercase `push_devices` cap, DO `revoked` persistence & safe WS close codes, `Number.isSafeInteger`, expired envelope conflict update, code-point safe push truncation, strict `bearer()` & `channelId <= 128`).
- [x] Add `relay/migrations/0006_prune_indexes.sql` and add comprehensive Wave 11 tests in `relay/test/relay.test.js`.
- [x] Harden Swift helper (`CameraCommands.swift`, `Disclaim.swift`, `BLEScan.swift`, `StatusAndNotify.swift`, `AppDelegate.swift`, `main.swift`) and `helper/build.sh` (Info.plist relink + atomic bundle staging), and verify `cd helper && swift build` compiles with 0 warnings/errors.
- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md`, add contract tests in `tests/test_helper_and_relay_wave11.py`, and run mutation sanity check + `make check`.
