# Proposal: Swift Helper & Cloudflare Relay Hardening (Wave 11)

## Why

Round 6 adversarial auditing of `relay/` and `helper/` surfaced 2 P0 and 3 P1 + 5 P2 bugs in the Cloudflare Worker relay and 4 P1 + 7 P2 bugs in the macOS Swift helper:

1. **Relay P0s**:
   - TOCTOU race between `authorizeOrBind()` and `handleUnpair()` allows a late writer to resurrect a revoked channel (and `handleUnpair()` swallowed D1 errors with bare `catch {}` outside the batch).
   - `readJsonWithLimit()` buffered the full request body via `request.arrayBuffer()` before enforcing `maxBytes`, enabling unauthenticated chunked-body OOM DoS.
2. **Relay P1s & P2s**:
   - Unbounded `push_devices` per channel can exceed Workers subrequest caps and silently drop APNs notifications; tokens weren't lowercased, risking duplicate rows.
   - `ChannelHub` did not persist revocation state across WS upgrade / message races and forwarded reserved RFC 6455 close codes (`1005`/`1006`/`1015`) into `ws.close()`.
   - Unsafe integers (`> MAX_SAFE_INTEGER`), expired-row `(channel, seq)` collisions, surrogate-splitting push truncation, whitespace-only bearer tokens / uncapped `channelId` length, and missing D1 prune indexes.
3. **Swift Helper P1s & P2s**:
   - `CameraCommands.swift` set `.photo`/`.high` unconditionally before checking `canAddInput`/`canSetSessionPreset` (breaking virtual/USB cameras), lacked runtime error / disconnect / first-frame stall watchdogs in `camstream`, skipped downscaling when only `--width` or `--height` was passed, and used wall-clock `Date()` instead of monotonic `systemUptime`.
   - `Disclaim.swift` had a signal-forwarding race window after `posix_spawn()`, exited 0 on `waitpid` error, passed raw `argv[0]` to `posix_spawn()`, and rejected empty/regional `DITING_LANG` (`zh-Hans`).
   - `helper/build.sh` shipped stale embedded `__TEXT,__info_plist` when only `Info.plist` changed and deleted `$BUNDLE` non-atomically before `iconutil`/`codesign`.
   - `BLEScan.swift` did not cancel `connectedTimer` on `.resetting` or repeated `.poweredOn`; `StatusAndNotify.swift` allowed `NaN`/`Infinity` in `DITING_LOC_SETTLE`; `AppDelegate.swift` kept `startUpdatingLocation()` running after settling, mapped `.poweredOff` as in-progress, and risked stalling when Location Services is globally disabled; `main.swift` launched the GUI on unknown `--flags` instead of exiting 64.

## What Changes

- **Cloudflare Relay (`relay/src/`, `relay/migrations/0006_prune_indexes.sql`, `relay/test/relay.test.js`)**: Atomic revoked-safe `INSERT ... WHERE NOT EXISTS` in `authorizeOrBind()`, revoked check in `authorizeExisting()`, batched `handleUnpair()` + `await hub.closeAll()`, streaming `readJsonWithLimit()` byte cap, per-channel 16-token cap + lowercase normalization in `push_devices`, persistent DO `"revoked"` flag + safe RFC 6455 close codes in `ChannelHub`, `Number.isSafeInteger`, expired-envelope overwrite on `ON CONFLICT`, code-point safe push truncation, strict `bearer()` + `channelId <= 128`, and D1 prune indexes.
- **macOS Swift Helper (`helper/Sources/diting-tianer/`, `helper/build.sh`)**: Safe preset fallback + runtime error/disconnect/stall watchdogs + single-axis downscale + monotonic clock in `CameraCommands.swift`; `sigprocmask`-protected `posix_spawn` + executable path resolution + `waitpid` check + regional `DITING_LANG` in `Disclaim.swift`; `Info.plist` mtime relink check + atomic staging in `helper/build.sh`; timer cleanup in `BLEScan.swift`; finite `DITING_LOC_SETTLE` check in `StatusAndNotify.swift`; location stop + `.poweredOff` status + global-disabled check + layout fit in `AppDelegate.swift`; strict flag handling in `main.swift`.

## Impact

- Affected specs: `companion-bridge`, `macos-helper`.
- Note: `relay/` changes merge to `main` with full Vitest coverage; production Cloudflare Worker deployment (`npm run migrate:remote && npm run deploy`) remains manual per `AGENTS.md`.
