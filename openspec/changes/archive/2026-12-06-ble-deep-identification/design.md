# Design: ble-deep-identification

- All reference data stays 100% offline-bundled under `src/diting/data/` and synced to `diting-mobile/assets/ble/` via `scripts/sync_protocol.py`.
- Every new decoder registers via `@register`, returns namespaced keys (`apple_proximity.*`, `mibeacon.*`, `fast_pair.*`, `bthome.*`, `matter.*`), and abstains (`return None`) on malformed or truncated frames without raising.
- `detect_advertisement()` remains conservative and deterministic: explicit manufacturer formats (Apple Continuity including exact AirPods/Beats model names, Microsoft CDP, Samsung SmartTag) take precedence over service-UUID detections (Eddystone, Tile, Find My, Xiaomi MiBeacon, Google Fast Pair, Matter, BTHome, SwitchBot, Qingping, Exposure Notification, standard GATT HID / Heart Rate / Fitness / LE Audio).
- Existing golden vectors in `ble-decoder-fixtures.json` stay intact; new vectors append coverage for every new decoder and classification branch.
