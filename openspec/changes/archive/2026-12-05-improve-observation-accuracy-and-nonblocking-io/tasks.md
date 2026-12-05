# Tasks

- [x] 1. Propose OpenSpec delta specs for acquisition, classification, detection, and analysis accuracy
- [x] 2. Update `tests/TESTING.md` and `docs/zh/TESTING.md` with PR 2A regression test entries
- [x] 3. Fix Swift helper (`open -n`, ARC pinning, strongest-first `sampleSecurity`, Eddystone-EID `0x30`) and verify `swift build`
- [x] 4. Reuse `SCDynamicStore` for IPv4/router lookup, preserve `6 GHz` band, align `apple_continuity.py` nibbles, and run `action_reroam` off the event loop
- [x] 5. Preserve NBNS/UPnP fields across LAN sweeps, fix Surface `gaming` misclassification, and handle IPv6 DNS/WAN targets cleanly in `latency.py`
- [x] 6. Fix `EnvironmentMonitor` neighbor window & true duration, `ThreatEngine` roam downgrade & VPN-jitter guard, `InsightEngine` `at_launch` filter, and `analyze.py` / `cli.py` epoch sort, roam attribution + `bisect_right`, `(date, hour)` population buckets, and T4 heartbeat exclusion
- [x] 7. Add unit tests, archive OpenSpec change, and pass full `make check`
