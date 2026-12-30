# diting companion relay

Zero-knowledge, end-to-end-encrypted store-and-forward and real-time WebSocket relay for `diting` desktop ↔ `diting-mobile` pairing, running on Cloudflare Workers + Durable Objects (`ChannelHub`) + D1.

The relay forwards **libsodium `secretbox` ciphertext only** and rings content-free APNs doorbells; it never holds the channel symmetric key and cannot inspect wireless snapshots, events, commands, or camera frames. The canonical wire contract lives in [`src/diting/companion/protocol/`](../src/diting/companion/protocol/) (`openspec/specs/companion-protocol/spec.md`).

## Endpoints & security model

- **`POST /v1/channel/:id`** — store one desktop→mobile ciphertext envelope (idempotent per `seq`; trust-on-first-use binds the channel to `sha256(bearer)`). Broadcasts wake notifications to connected WebSocket peers and, if an APNs token is registered, dispatches an APNs push (`mutable-content: 1`, category-only `opaque` doorbell by default so the iPhone Notification Service Extension decrypts the payload locally on-device).
- **`GET /v1/channel/:id?since=N`** — ordered cursor pull of envelopes with `seq > N` (excluding expired rows), updating an opaque, privacy-preserving 90 s presence slot (`sha256(channel + ":" + cf-connecting-ip)` — never raw IP or device ID).
- **`GET /v1/channel/:id/ws`** — authenticated Durable Object (`ChannelHub`) WebSocket upgrade for low-latency bidirectional wakeup, sealed mobile→desktop commands (`lan.refresh`, `lan.wol`, `lan.port_scan`, `device.alias`, `checkup.run`, `cam.*`), and live opt-in camera frames.
- **`POST /v1/channel/:id/commands` & `GET /v1/channel/:id/commands?since=N`** — authenticated HTTP fallback queue for sealed mobile→desktop control envelopes.
- **`GET /v1/channel/:id/presence`** — read-only active puller/WebSocket count (`{ "active": N, "ttl_s": 90, "as_of": "…" }`) displayed on desktop pairing surfaces without inflating presence.
- **`POST /v1/channel/:id/apns`** — register or update the mobile consumer's hex-validated APNs token (`{ "token": "...", "sandbox": false }`).
- **`DELETE /v1/channel/:id`** — unpair: purges envelopes, commands, APNs tokens, and presence rows, and writes a **tombstone** so subsequent hits to a revoked channel return `410 Gone` cleanly.

Authentication bearer = `urlsafe_b64(HMAC-SHA256(channel_key, "diting-companion/v1 relay-auth"))`, derived identically in Python and Dart. Only `sha256(bearer)` is persisted in D1.

## Production instance

- **Canonical URL**: `https://diting-relay.ccy.dev` (`DEFAULT_RELAY_URL` in `src/diting/companion/__init__.py`, custom domain route in [`wrangler.jsonc`](wrangler.jsonc))
- **Bindings**: D1 `DB` (`diting-companion`), Durable Object `CHANNEL_HUB` (`ChannelHub`), hourly TTL purge Cron (`0 * * * *`)

## Deploy (manual — merging to `main` does not auto-deploy)

```bash
cd relay
npm ci
npm run migrate:remote
# Configure APNs token-auth secrets once (never put secrets in wrangler.jsonc):
npx wrangler secret put APNS_KEY         # .p8 PEM contents
npx wrangler secret put APNS_KEY_ID      # 10-char Apple Key ID
npx wrangler secret put APNS_TEAM_ID     # 10-char Apple Team ID
npm run deploy
```

## Test

```bash
cd relay
npm ci
npm test    # 54 vitest cases running inside Cloudflare workerd + local D1 + Durable Objects
```

`test/relay.test.js` covers store/forward, cursor pagination, idempotency, TTL expiry & Cron pruning, TOFU bearer auth (`401` / `403` / `404`), `410 Gone` revocation tombstones, body-size limits (`413`), Durable Object WebSocket push & command round-trips, and `opaque` vs `summary` APNs payload verification.
