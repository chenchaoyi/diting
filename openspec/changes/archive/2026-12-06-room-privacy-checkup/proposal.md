# Proposal: Room Privacy / Hidden-Camera Checkup

## Why

Travelers and auditors in hotel rooms or short-term rentals often want a fast,
zero-extra-hardware privacy checkup before settling in. Today `diting` already
discovers LAN hosts (`LANInventoryPoller`) and nearby Wi-Fi APs (`_helper.scan`),
but it does not correlate camera-specific LAN protocols (ONVIF WS-Discovery,
RTSP/RTMP/vendor camera ports) or spy-camera direct-AP Wi-Fi fingerprints into a
single explicit checkup workflow.

Because macOS laptops cannot measure sub-GHz memory EMR (the USENIX '24 ESauron
physical layer requires dedicated SDR hardware), this capability stays strictly
within real, verifiable local signals and explicitly communicates its physical
boundary (offline SD-card or cellular-only cameras cannot be detected over LAN
or Wi-Fi).

## What Changes

1. **Camera checkup engine (`src/diting/camera_checkup.py`)**:
   - ONVIF WS-Discovery multicast probe (`239.255.255.250:3702`,
     `dn:NetworkVideoTransmitter`) with pure XML response parsing.
   - Explicit on-demand camera TCP port probe (`554`, `8554`, `1935`, `8000`,
     `37777`) strictly inside user-invoked `checkup` (never inside the passive
     background `LANInventoryPoller`).
   - LAN host camera assessment (`high` / `medium` confidence with explicit
     evidence strings) combining ONVIF discovery, camera TCP ports, OUI vendor,
     UPnP server header, and Bonjour/hostname hints.
   - Wi-Fi spy-camera AP assessment matching common direct-AP spy-cam SSID
     prefixes (`IPC-*`, `MV\d{5,}`, `V380*`, `YCC365*`, `HDWiFiCam*`,
     `CARE-AP*`, `DGK-*`, `LOOKCAM*`, `HIDVCAM*`, `BVCAM*`, `MYCAM*`) and
     very close-range hidden SSIDs (`RSSI >= -55 dBm`).
2. **Expanded passive camera vendor fingerprints (`src/diting/lan_classify.py`)**:
   - Add common consumer/OEM IP camera & camera-SoC vendor needles (`xiongmai`,
     `wyze`, `eufy`, `foscam`, `arlo`, `ring`, `blink`, `xiaoyi`,
     `yi technology`, `hisilicon`, `ingenic`) to `_CAMERA_VENDOR_NEEDLES`.
3. **New CLI verb `diting checkup` (`src/diting/cli/checkup_cmd.py`)**:
   - Registered in `registry.py` (`_COMMANDS` + `_usage()`), `main.py`, and
     `cli/__init__.py`.
   - Supports `--json`, `--no-ports`, `--no-wifi`, `--duration D`, and `--help`.
   - Bilingual EN/ZH terminal summary with clear physical-limitation notice.

## Impact

- Passive `LANInventoryPoller` stays untouched (no TCP port scanning or raw
  sockets in background polling).
- Zero new third-party dependencies (stdlib `asyncio`, `socket`, `xml.etree`).
- Full EN/ZH parity in `src/diting/i18n.py`, `README.md`, `docs/zh/README.md`,
  `tests/TESTING.md`, and `docs/zh/TESTING.md`.
