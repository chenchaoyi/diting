# Design: Room Privacy / Hidden-Camera Checkup

## Architecture

- **Pure, testable parsing & scoring in `src/diting/camera_checkup.py`**:
  - `OnvifCamera`, `CameraFinding`, `WifiCameraFinding`, `CheckupReport`
    frozen dataclasses.
  - `build_onvif_probe_packet(message_id)` + `parse_onvif_probe_match(xml_bytes, source_ip)`:
    pure stdlib XML parsing using `xml.etree.ElementTree`, stripping namespaces
    tolerantly and extracting `XAddrs`, `Types`, `Scopes`, and `onvif://www.onvif.org/hardware/...`
    / `name/...` metadata. Never raises on malformed XML.
  - `probe_onvif_ws_discovery(timeout_s=2.5)`: UDP multicast to
    `239.255.255.250:3702`, fail-soft on socket/OS error.
  - `probe_camera_ports(ip, ports=CAMERA_TCP_PORTS, timeout_s=0.6)`:
    bounded `asyncio.open_connection` checks on `(554, 8554, 1935, 8000, 37777)`
    excluding `is_self` and `is_gateway` by default to prevent false positives
    on local routers/hosts.
  - `assess_lan_host_camera(host, *, open_ports=(), onvif=None)`:
    - `high`: ONVIF WS-Discovery reply, OR RTSP/RTMP/vendor camera port open
      combined with camera vendor/UPnP/Bonjour/hostname signal, OR multiple
      camera streaming ports (`554`/`8554`/`1935`) open.
    - `medium`: single camera port open (`554`, `8554`, `1935`, `8000`, `37777`),
      OR camera OUI vendor / camera UPnP server / camera hostname/Bonjour cue
      without confirmed stream port.
  - `assess_wifi_ap_spycam(ap)`:
    - `high`: SSID matches known cheap Wi-Fi spy-camera AP regexes (`IPC-`,
      `MV\d{5,}`, `V380`, `YCC365`, `HDWiFiCam`, `CARE-AP`, `DGK-`,
      `LOOKCAM`, `HIDVCAM`, `BVCAM`, `MYCAM`).
    - `medium`: hidden/empty SSID with strong close-range signal
      (`rssi_dbm >= -55`).
- **CLI integration (`src/diting/cli/checkup_cmd.py`)**:
  - Follows lazy-import rule: `diting checkup --help` and other offline commands
    do not eagerly import `diting.macos_backend`.
  - Verdict: `"findings"` when any `lan_findings` or `wifi_findings` exist,
    else `"clear"`.
  - Exit codes: `0` checkup completed (whether clear or findings — structured
    verdict carries the result so automation scripts can pipe `--json` cleanly),
    `1` when both LAN and Wi-Fi collection failed, `2` usage error.
  - Always includes an explicit `limitations` list in JSON and human output
    reminding the user that offline SD-card / cellular cameras require physical
    or optical inspection.
