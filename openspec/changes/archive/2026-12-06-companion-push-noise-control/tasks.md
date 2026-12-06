# Tasks: companion-push-noise-control

- [x] Document test coverage additions in `tests/TESTING.md` and `docs/zh/TESTING.md`
- [x] Add silent-vs-audible push policy classification and post-`network_change` warmup window in `src/diting/companion/push_policy.py` and wire `CompanionSink.offer()`
- [x] Add `apns-collapse-id` for non-insight pushes in `relay/src/apns.js` and `relay/src/index.js`, and optional `?limit=` clamping on `handlePull`
- [x] Add unit tests in `tests/test_companion_sender.py` and `relay/test/relay.test.js`
- [x] Validate OpenSpec change and run full local gate (`make check`)
