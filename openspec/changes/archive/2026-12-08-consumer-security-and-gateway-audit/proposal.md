# Change: Consumer Security Checkup 2.0, Gateway Audit & Random-MAC Detection

## Why

Competitive analysis against Fing highlighted two high-leverage consumer-security gaps that elevate `diting` from a signal-monitoring tool into a clear, scenario-driven home and travel guard:

1. **Hidden-camera & surveillance verification (`diting checkup`)**: TCP port connectivity alone can misclassify generic web servers and miss white-label IP cameras (`34567`, `8899`, `10554`) or spoofed MACs. Lightweight read-only RTSP `OPTIONS` and HTTP `<title>` / `WWW-Authenticate` banner checks confirm real cameras with far fewer false positives, and adding BLE personal-tracker / spy-cam beacon checks (AirTag/Find My, SmartTag, Tile, Chipolo, Google FMDN, Tuya/IPC) unifies LAN, Wi-Fi, and BLE privacy auditing.
2. **Router & Gateway Security Audit + Random-MAC Awareness**: Consumers want to know whether their home router leaks external ports via UPnP IGD / NAT-PMP, exposes risky admin ports (`21`/`22`/`23`/`445`/`7547`), or suffers DNS NXDOMAIN hijacking — and want randomized privacy MAC addresses (`LAA`) clearly flagged so family phones aren't mistaken for Wi-Fi piggybackers.

## What Changes

- **Upgraded `camera_checkup.py` & `diting checkup`**:
  - Expand camera TCP probes (`554`, `8554`, `1935`, `8000`, `8080`, `8899`, `10554`, `34567`, `37777`) with read-only RTSP `OPTIONS * RTSP/1.0` verification and HTTP `<title>` / `WWW-Authenticate` camera banner parsing.
  - Add BLE personal-tracker & spy-cam checkup assessment (`assess_ble_surveillance`: AirTag/Find My, Samsung SmartTag, Tile, Chipolo, Google FMDN, BLE spy-cam/Tuya beacons).
  - Integrate **Gateway Security Audit** (`gateway_audit.py`: UPnP IGD `GetGenericPortMappingEntry` enumeration, NAT-PMP UDP `5351` probe, gateway risky management ports, DNS resolution latency + NXDOMAIN hijack check) into `diting checkup` (with `--no-gateway` / `--no-ble` flags and full EN/ZH output).
- **Random MAC (LAA) Detection**:
  - Add pure IEEE 802.3 LAA detector `is_random_mac(mac)` in `lan_classify.py` and surface `is_random_mac` on `LANHost` / JSON snapshots so consumers distinguish privacy-randomized family devices from unknown hardware.

## Surfaces

- **Desktop (`wifiscope` Python CLI/analyzers)**: `src/diting/camera_checkup.py`, `src/diting/gateway_audit.py`, `src/diting/lan_classify.py`, `src/diting/lan.py`, `src/diting/cli/checkup_cmd.py`, `src/diting/cli/registry.py`, `src/diting/i18n.py`, docs & tests.
- **Relay (`relay/`)**: No changes.
- **Mobile (`diting-mobile`)**: Paired consumer UX upgrades (Room Checkup 2.0, Tracker Radar, Trusted Devices / Anti-Piggybacking, Open Port Scanner, Gateway Audit, Outage Log) land in sibling repo Wave 2.

## Non-goals

- No MCP server in this change (deferred).
- No ARP-spoofing device blocking/disconnecting (unsafe on modern routers/IPv6/WPA3).
- No destructive router mutations (all UPnP/NAT-PMP/port operations are strictly read-only).
