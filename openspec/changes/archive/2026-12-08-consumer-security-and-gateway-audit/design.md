# Design: Checkup 2.0, Gateway Audit, and Random MAC Detection

## 1. Camera Checkup 2.0 (`src/diting/camera_checkup.py`)

- Expand `CAMERA_TCP_PORTS` to `(554, 8554, 1935, 8000, 8080, 8899, 10554, 34567, 37777)`.
- Keep generic web ports (`8000`, `8080`, `8899`) gated on corroboration (HTTP camera banner, ONVIF, strong streaming port, or camera vendor/name) so ordinary dev servers and routers never trigger false positives.
- **RTSP `OPTIONS` probe**: For open `554`/`8554`/`10554`, send `OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n` (0.6s timeout, max 2 KB read) and parse `RTSP/1.0` response + `Server:` header. Confirmed RTSP reply promotes finding confidence to `high`.
- **HTTP Banner peek**: For open `8000`/`8080`/`8899` (and port `80` when a host is already under checkup), send `GET / HTTP/1.0\r\nHost: <ip>\r\n\r\n` (0.6s timeout, max 4 KB read) and extract `<title>`, `Server:`, and `WWW-Authenticate:` realm — matching camera keywords (`ipcam`, `ip camera`, `hikvision`, `dahua`, `netsurveillance`, `dvr`, `nvr`, `v380`, `reolink`, `foscam`, `axis`, `webcam`).
- **BLE Surveillance & Tracker Checkup**: Pure `assess_ble_surveillance(device)` flags personal trackers (AirTag / Find My `0x12`, Samsung SmartTag `FD5A`, Tile `FEED`, Chipolo `FE33`, Google Find My Device `FE2C`) and BLE spy-cam / provisioning beacons (`IPC-*`, `V380*`, `LookCam*`, Tuya `FD50` with camera name) with honest category + RSSI.

## 2. Gateway Security Audit (`src/diting/gateway_audit.py`)

Strictly read-only, bounded timeouts, fail-soft (never raises):

- **UPnP IGD Port Mapping Enumeration**:
  - Send SSDP M-SEARCH for `urn:schemas-upnp-org:device:InternetGatewayDevice:1` (and `:2`), fetch device description XML strictly from LAN IP (`_is_lan_url` guard), locate `WANIPConnection` / `WANPPPConnection` `controlURL`, and iterate `GetGenericPortMappingEntry` (index 0..31 cap, 1s per SOAP call) to collect active `(external_port, protocol, internal_client, internal_port, description, enabled)` rules.
  - Pure XML parsers with DTD/entity rejection (`EntityDeclHandler`), matching `camera_checkup.py`.
- **NAT-PMP Exposure Check**:
  - Send 2-byte NAT-PMP external address request (`b"\x00\x00"`) to `(gateway_ip, 5351)` UDP (0.8s timeout). Valid 12-byte response starting with `0x00 0x80` confirms NAT-PMP is enabled and returns the reported external IPv4.
- **Gateway Risky Management Ports**:
  - Bounded TCP probe on gateway IP for `(21, 22, 23, 80, 443, 445, 5555, 7547, 8080)`: flag `23 (Telnet)`, `21 (FTP)`, `445 (SMB)`, `5555 (ADB)`, `7547 (TR-069)` as risky; note `80`/`8080` unencrypted HTTP admin.
- **DNS Latency & NXDOMAIN Hijack Check**:
  - Measure system resolver RTT for a normal hostname (`example.com`) and probe a random guaranteed-nonexistent `.invalid` hostname (`diting-nxcheck-<rand>.invalid`) to detect ISP NXDOMAIN hijacking (where non-existent domains resolve to an IP instead of raising `gaierror`).

## 3. Random MAC (LAA) Detection (`src/diting/lan_classify.py` & `lan.py`)

- Pure function `is_random_mac(mac: str | None) -> bool`: parses first octet of `XX:XX:XX:XX:XX:XX` (or `-`), returns `True` iff `(b0 & 0x02) != 0 and (b0 & 0x01) == 0` (IEEE 802.3 Locally Administered Unicast Address).
- Exposed on `LANHost` / JSON serialization (`is_random_mac: bool`) so consumers immediately see when a "new" device is using Private Wi-Fi Address.
