# Design: Wi-Fi, RF-stir, LAN, Bonjour, Checkup, Troubleshoot, and Analysis accuracy

## EnvironmentMonitor physical-radio deduplication

Enterprise APs broadcast 4–8 virtual SSIDs sharing the same physical radio (same inventory AP name or `/44` BSSID prefix `bssid[:16]`). `EnvironmentMonitor._radio_key(bssid)` maps each BSSID to its resolved inventory AP name (when mapped) or its `/44` prefix (`aa:bb:cc:dd:ee:f`, i.e., stripping the last hex nibble). In `fire_events()`:
- `co_located` redundancy fusion counts distinct physical radio keys rather than virtual BSSIDs.
- Multiple firing virtual BSSIDs on the same physical radio collapse to a single `RFStirEvent` (strongest magnitude, preferring the currently associated/named SSID), and sibling virtual BSSIDs on that radio are disarmed together for the episode.

## Wi-Fi scoring, Beacon IE preservation, and bonded 5 GHz channels

- `_merge_current()` copies `bss_load_pct`, `bss_station_count`, `supports_802_11r/k/v`, and falls back to `r.country_code`/`r.security` when replacing an existing scan row `r`.
- `_security_compatible(a, b)` treats transitional modes (`WPA3 Transition` ↔ `WPA2 Personal`/`WPA3 Personal`, `WPA Personal Mixed` ↔ `WPA2 Personal`, `OWE Transition` ↔ `OWE`/`Open`) as compatible in `_link_score()`.
- `_recommended_channel()` computes the bonded 40/80/160 MHz channel block for each 5 GHz AP (e.g., 80 MHz block `{36, 40, 44, 48}`), penalizing every channel occupied by a wide AP rather than only its primary channel.
- `emit_scan_summary()` uses `_current_channel_load(results, conn)` (band-aware, excluding current BSSID).

## LAN inventory & Bonjour concurrency

- `LANInventoryPoller` accepts `bonjour_poller_provider` (callable returning `BonjourPoller | None`) resolved on each sweep and re-queried after active probes finish.
- `_lan_display_name(host)` returns `host.bonjour_name or host.upnp_friendly_name or host.nbns_name or host.hostname`, used consistently across `_lan_row_line`, `LANDetailScreen`, and `_lan_diagnostic_lines`.
- `self` host consults `bonjour_index.get(conn.ip_address)` and runs `_classify_device()`.
- `lan_classify.py` places `_BONJOUR_MAC_NEEDLES` ahead of `_BONJOUR_NAS_NEEDLES`, maps desktop M-series model IDs (`Mac14,3/8/12/13/14`, `Mac15,14`, `Mac16,9/10/11`) to `"desktop"`, and removes `"anker"` from `_SPEAKER_VENDOR_NEEDLES`.
- `BonjourPoller` resolves queued `add`/`update` callbacks concurrently via `asyncio.Semaphore(8)` and exposes `reset_network()` invoked on `NetworkChangeEvent`.
- `probe_ssdp()` upgrades a cached IP entry when a later packet is `upnp:rootdevice` or carries `LOCATION` that an earlier sub-service reply lacked.

## Checkup, Troubleshoot, and Analysis

- `camera_checkup.py`: `probe_host_banners()` probes port 80 directly for HTTP camera banners alongside open `_HTTP_BANNER_PORTS`; ONVIF responder IPs are unioned into port-probing targets; co-located hidden VAP suppression triggers at `>= 1` named SSID on the same `/44` radio; overly broad banner tokens (`goahead-webs`, bare `axis`, bare `tapo`) are tightened; BLE trackers weaker than `-85 dBm` are assigned `confidence="medium"`.
- `gateway_audit.py`: UPnP IGD with 0 active mappings stays informational (`verdict="clear"` unless risky ports, active UPnP mappings, NAT-PMP, or DNS hijack exist); `probe_upnp_igd(gateway_ip=...)` filters SSDP replies to `gateway_ip` when supplied.
- `troubleshoot_cmd.py`: skips `tx_rate < 100` warning when `conn.tx_rate_idle` is True; checks `report.coverage` and `report.network_changes` in log mode; adds ZH regexes for normal/warn `RSSI` and `SNR` summaries.
- `analysis/aggregators.py`: `_PerNetworkAcc` only overrides `bssid` with `ev_bssid` on link/connection/roam events so neighbor `rf_stir` events stay grouped under the active associated network.
