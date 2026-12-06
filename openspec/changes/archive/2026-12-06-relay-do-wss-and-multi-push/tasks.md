## 1. Relay Durable Object, WSS, Multi-Device Push & Custom Domain
- [x] Add `relay/migrations/0004_push_devices.sql` for multi-device APNs registrations
- [x] Add `relay/src/channel_hub.js` SQLite-backed Durable Object with Hibernatable WebSockets
- [x] Update `relay/src/apns.js` (`mutable-content: 1`, `time-sensitive` interruption level, `seq` hint)
- [x] Update `relay/src/index.js` and `relay/wrangler.jsonc` (`diting-relay.ccy.dev`, DO binding, `/ws` route, multi-device fanout)
- [x] Expand `relay/test/relay.test.js` covering multi-device APNs fanout, NSE payload fields, and Durable Object WebSocket fanout/presence/unpair

## 2. Desktop Default Domain & Stdlib WSS Wake Client
- [x] Update `DEFAULT_RELAY_URL` to `https://diting-relay.ccy.dev` in `src/diting/companion/__init__.py`
- [x] Implement zero-dependency asyncio RFC 6455 wake client in `src/diting/companion/ws_client.py` and integrate optional WSS wake into `src/diting/companion/runtime.py`
- [x] Add unit tests in `tests/test_companion_ws.py` and update `tests/TESTING.md` + `docs/zh/TESTING.md`

## 3. Verification
- [x] Run full local gate `make check` (`ruff`, `pytest` EN/ZH, `relay` vitest, regression snapshots, `check-design.sh`)
