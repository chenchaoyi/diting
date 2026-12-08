# Tasks

- [x] Add `is_random_mac(mac)` IEEE 802.3 LAA detection in `src/diting/lan_classify.py` and delegate `LANHost.is_randomised_mac` to it.
- [x] Upgrade `src/diting/camera_checkup.py` with expanded camera TCP ports (`8080`, `8899`, `10554`, `34567`), read-only RTSP `OPTIONS` verification, HTTP `<title>`/`WWW-Authenticate` banner peek, and `assess_ble_surveillance()` for personal trackers & BLE spy-cam beacons.
- [x] Add `src/diting/gateway_audit.py` implementing read-only UPnP IGD port-mapping enumeration, NAT-PMP (`UDP 5351`) detection, gateway risky management port audit, and DNS latency/NXDOMAIN hijack check, and integrate into `diting checkup` (`--no-gateway`, `--no-ble`) with full EN/ZH `i18n.py` parity.
- [x] Update `tests/TESTING.md`, `docs/zh/TESTING.md`, `README.md`, and `docs/zh/README.md`, and add unit tests with mutation sanity for random MAC, camera RTSP/HTTP/BLE checks, and gateway audit.
- [x] Run full local `make check` gate (`ruff`, `pytest` EN+ZH, `relay npm test`, `tui_snapshot --check`, `check-design.sh`).
