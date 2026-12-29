# Proposal: Wi-Fi, RF-stir, LAN, Bonjour, Checkup, Troubleshoot, and Analysis accuracy

## Why

Live office captures of `diting v2.3.4` and a full sensing/analytics audit identified high-impact aggregation and accuracy defects across Wi-Fi, RF-stir, LAN, Bonjour, Checkup, Troubleshoot, and Analysis:

1. **RF-stir multi-BSSID spam & false high-confidence fusion**: Enterprise APs broadcasting multiple virtual SSIDs on one physical radio (`1c:28:af:5e:b3:60/61/63/64`) emit 3–4 duplicate `rf_stir` events at the exact same timestamp and falsely count as ≥2 independent co-located APs.
2. **Wi-Fi scoring & Beacon IE loss**: `_merge_current()` wipes Beacon IE fields (`802.11r/k/v`, BSS load, station count) on the associated AP; `_helper.py:_SECURITY` omits `WPA3 Transition` causing a bogus `-15` roam penalty; 5 GHz channel recommendations ignore 40/80/160 MHz channel bonding; `emit_scan_summary` `co_channel_count` ignores band and current BSSID; `WifiDetailScreen` permits joining the already-connected BSSID.
3. **LAN & Bonjour accuracy**: `LANInventoryPoller` captures `self._mdns_poller` by value (permanently `None` on fast `n` cycling); LAN table & detail modal ignore `nbns_name`/`upnp_friendly_name`; "this Mac" (`self` row) lacks Bonjour enrichment and `device_class`; `lan_classify.py` mislabels SMB Macs as `nas`, M-series Mac mini/Studio as `laptop`, and Anker docks as `speaker`; `BonjourPoller` serializes up to 32×1.5s `async_request` calls (48s stall) and never resets on network switches; `probe_ssdp()` drops root-device XML on first-packet-wins.
4. **Checkup, Troubleshoot & Analysis**: `camera_checkup.py` port 80 HTTP banner probe is unreachable dead code, ONVIF responders outside ARP skip port probing, single-SSID mesh hidden backhauls and 0-mapping UPnP IGD flip room checkup to `Verdict: FINDINGS`, distant (`< -85 dBm`) office AirTags report `"high"` confidence, `troubleshoot` flags idle `tx_rate` and misses ZH RSSI/SNR localization, and `_PerNetworkAcc` fabricates phantom neighbor-BSSID networks.

## What Changes

- Deduplicate `EnvironmentMonitor.fire_events()` and `co_located` redundancy fusion by physical radio cluster.
- Complete `_helper.py:_SECURITY`, add Wi-Fi 7 (`802.11be`) to `macos_backend.py`, preserve Beacon IE fields in `_merge_current()`, treat compatible transitional security families as compatible in `_link_score()`, account for bonded 40/80/160 MHz channels in 5 GHz `_recommended_channel()` / `_channel_hint()`, use band-aware `_current_channel_load()` for `emit_scan_summary`, and guard same-BSSID join in `WifiDetailScreen`.
- Resolve `BonjourPoller` dynamically via `bonjour_poller_provider` in `LANInventoryPoller`, display `upnp_friendly_name`/`nbns_name` in LAN table and modal, enrich `self` row with Bonjour + `device_class`, fix `lan_classify.py` Mac SMB/desktop/Anker rules, resolve Bonjour `async_request` concurrently with network-change reset, use layered OUI in `mdns.py`/`network.py`, and prefer root-device / richer responses in `probe_ssdp()`.
- Wire port 80 HTTP banner probing and ONVIF targets in `camera_checkup.py`, relax co-located hidden VAP suppression to `>= 1` named SSID on the same `/44` radio, narrow overly broad HTTP camera needles, downgrade distant (`< -85 dBm`) BLE trackers to `medium` confidence, treat 0-mapping UPnP IGD as informational (not flipping verdict to `findings`), filter `probe_upnp_igd` to `gateway_ip`, skip idle `tx_rate` warning + localize RSSI/SNR in `troubleshoot_cmd.py`, and prevent neighbor `rf_stir` BSSIDs from fabricating phantom networks in `_PerNetworkAcc`.

## Capabilities

### Modified Capabilities
- `environment-monitor`: Physical-radio deduplication for `rf_stir` emission and `co_located` redundancy fusion.
- `wifi-scanning`: Complete `_helper.py:_SECURITY`, Wi-Fi 7 `802.11be`, Beacon IE preservation in `_merge_current()`, transitional security compatibility, 5 GHz channel-width overlap awareness, and band-aware `co_channel_count`.
- `lan-inventory`: Dynamic `bonjour_poller_provider`, NBNS/UPnP name display in LAN list & modal, `self` row Bonjour enrichment, refined `lan_classify` Mac/Anker rules, and root-device preference in SSDP.
- `mdns-scanning`: Bounded concurrent service resolution, network-change state reset, and layered OUI lookup.
- `cli`: Checkup port 80 banner & ONVIF target wiring, single-SSID mesh VAP suppression, 0-mapping UPnP IGD non-finding posture, distant tracker `medium` confidence, idle `tx_rate` guard & ZH RSSI/SNR localization in `troubleshoot`.
- `analyze`: Attribute neighbor `rf_stir` events to the active associated network in `_PerNetworkAcc`.
