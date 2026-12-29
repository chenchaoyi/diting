# Proposal: TUI, Gateway Audit, mDNS & Decoder Hardening (Wave 10)

## Why

Round 6 adversarial auditing of the TUI, gateway security audit, mDNS poller, and BLE decoders uncovered 1 P0 crash, 7 P1 bugs (including SSRF, stuck resize layout, paused-mode memory leak, `--no-companion` bypass, and spec contradictions), and 8 P2 UX/protocol bugs:

1. **P0 (`tui/app.py:1437`)**: `DitingApp._fire_network_change()` references nonexistent `self._familiarity` (the attribute is `self._familiarity_store`), crashing with `AttributeError` on every Wi-Fi switch while BLE devices are visible and permanently killing the latency worker.
2. **P1 (`gateway_audit.py`)**: `is_lan_http_url()` permits link-local/IMDS (`169.254.169.254`), `parse_ssdp_igd_location()` / `parse_igd_control_url()` do not pin the host to `gateway_ip` (allowing cross-host HTTP POST SSRF), and `build_upnp_port_mapping_soap()` interpolates `service_type` unescaped.
3. **P1 (`tui/app.py:2041-2051`)**: Textual stops resize events in `App._on_resize`, leaving `DitingApp.on_resize` dead and `-short-screen` permanently stuck after terminal resize (and targeting `self.screen` instead of `self.screen_stack[0]`).
4. **P1 (`tui/app.py`, `ble.py`, `mdns.py`, `lan.py`)**: Pausing the TUI (`p`) skips `poller.drain_transitions()`, leaking unbounded `_pending_transitions` lists and flooding stale events upon unpause.
5. **P1 (`tui/formatters.py`, `tui/info_modals.py`)**: `_presence_age_text()` crashes on naive ISO timestamps; `CompanionScreen` ignores `--no-companion` (`DITING_COMPANION=0`) and still generates/writes `diting-companion.json` or calls remote `delete_remote_channel`; `_link_target_text()` renders `"WAN WAN unreachable"`; `_health_line()` contradicts `_link_score()` at `-67` / `-68..-74` / `-75 dBm`.
6. **P2**: mDNS active probes starve services past #32; `NetworkChangeEvent` isn't written to `EventsPanel`; `r` rescan on Bonjour silently rescans Wi-Fi; MiBeacon `0x1019` `0x02` ("left open timeout") decodes as closed; `BonjourDetailScreen.sync_to_app_selection` keeps stale cross-surface refs; `LANProbeConsentScreen` can stick on `[ wait 2s ]`; `EventsPanel` rewrites up to 1000 lines on out-of-order BLE arrivals; `_channel_hint` ignores band.

## What Changes

- Fix `DitingApp._fire_network_change()` (`_familiarity_store`, `EventsPanel` append, exception isolation in `_consume_latency_events()`), `_on_resize` + `screen_stack[0]` `-short-screen` toggling, `p` pause transition draining, and `r` rescan handling on `mdns`/`lan`.
- Harden `gateway_audit.py` against link-local/IMDS & cross-host SSRF and XML attribute injection.
- Bound `_pending_transitions` with `deque(maxlen=2000)` in `BLEPoller`, `BonjourPoller`, and `LANInventoryPoller`; rotate mDNS active keepalive probes fairly across all tracked services.
- Fix `formatters.py` (`_presence_age_text` naive TZ, `_link_target_text` single `"WAN unreachable"`, `_health_line` `< -75` / `< -67` + `usable signal`, band-aware `_channel_hint`), `CompanionScreen` `--no-companion` gating, `BonjourDetailScreen.sync_to_app_selection()` refresh, `LANProbeConsentScreen` timer reschedule, `EventsPanel` 200-row strip cap + scroll preservation, and `mibeacon.py` `0x1019` door-timeout decoding.

## Impact

- Affected specs: `tui-shell`, `roam-detection`, `mdns-scanning`, `ble-decoders`, `companion-bridge`, `lan-inventory`.
