# Proposal: Eliminate BLE Tracker & Fake-IP DNS False Positives and Polish TUI Warm-up/Bonjour

## Why
Real-environment verification uncovered three high-signal false positives in `diting checkup` (nearby 2-byte Apple `0x12` heartbeats, Google Fast Pair `FE2C` headphones, and local Fake-IP TUN proxies like `172.19.x.x` / `198.18.0.0/15`), plus two TUI display rough edges (BLE warm-up mislabeling granted permissions as ungranted, and Bonjour SSH/HTTP rows on a Mac showing `(unknown)` instead of inheriting sibling host vendor).

## What Changes
- Parse Apple Continuity `0x12` TLV length in `camera_checkup.py` (flag only separated `len >= 21` offline beacons; ignore `12 02` nearby heartbeats & `0x07` AirPods compound frames) and replace `FE2C` with `FEAA` frame `0x40`/`0x41` for Google FMDN.
- Probe two distinct random `.invalid` hostnames in `gateway_audit.py` and classify rotating private/CGNAT IPs or RFC 2544 `198.18.0.0/15` as a local Fake-IP VPN/proxy instead of DNS NXDOMAIN hijacking.
- Show BLE warm-up copy when `permission_state == "unknown"` and inherit known Bonjour vendor across sibling services on the same normalized host.
