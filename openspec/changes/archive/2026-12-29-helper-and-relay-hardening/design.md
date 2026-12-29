# Design: Swift Helper & Cloudflare Relay Hardening (Wave 11)

## Key Decisions

1. **Atomic revocation & streaming body cap in `relay/`**:
   - `authorizeOrBind()` inserts into `channels` with `WHERE NOT EXISTS (SELECT 1 FROM revoked_channels WHERE channel = ?)` so a concurrent unpair cannot be resurrected.
   - `authorizeExisting()` verifies `revoked_channels` even when a `channels` row exists.
   - `readJsonWithLimit()` streams `request.body.getReader()` chunks and aborts immediately with `413` if cumulative bytes exceed `maxBytes`.
   - `ChannelHub.closeAll()` persists `revoked = true` in Durable Object storage before closing sockets; `fetch()` returns `403` and `webSocketMessage()` closes sockets when revoked.
   - `push_devices` normalizes tokens to lowercase and caps each channel to the 16 most recently updated tokens.
2. **Swift helper lifecycle & build safety**:
   - `CameraCommands.swift` adds the input first and chooses the best preset via `canSetSessionPreset`, observes `AVCaptureSession.runtimeErrorNotification` + `AVCaptureDevice.wasDisconnectedNotification`, installs a 10 s first-frame watchdog in `camstream`, supports single-axis `--width`/`--height`, and uses `ProcessInfo.processInfo.systemUptime`.
   - `Disclaim.swift` blocks `SIGTERM`/`SIGINT`/`SIGHUP` across `posix_spawn` (passing `POSIX_SPAWN_SETSIGMASK` with an empty mask for the child), resolves executable path via `Bundle.main.executablePath`, checks `waitpid` failure, and honors `DITING_LANG` prefixes like `zh-Hans`.
   - `helper/build.sh` removes stale `$BIN_PATH` when `Info.plist` is newer so `-sectcreate __TEXT __info_plist` relinks, and stages + signs `$BUNDLE.tmp.$$` before swapping atomically into `$BUNDLE`.
