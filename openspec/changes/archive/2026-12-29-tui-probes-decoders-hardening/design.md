# Design: TUI, Gateway Audit, mDNS & Decoder Hardening (Wave 10)

## Key Decisions

1. **`DitingApp` network-change & pause/resize reliability**:
   - Use `self._familiarity_store` in `_fire_network_change()`, append `NetworkChangeEvent` to `#roam` (`EventsPanel`), and guard `_fire_network_change()` inside `_consume_latency_events()` so an unexpected exception never kills the latency loop.
   - Override `async def _on_resize(self, event)` calling `await super()._on_resize(event)` then `self._sync_short_screen_class()` targeting `self.screen_stack[0]`.
   - When `self._paused` is true, drain & discard `poller.drain_transitions()` in BLE/mDNS/LAN consumers and bound `_pending_transitions` to `deque(maxlen=2000)` in all three pollers.
2. **Gateway audit SSRF & SOAP escaping**:
   - `is_lan_http_url(url, *, expected_ip=None)` allows RFC 1918 IPv4 only (excluding link-local/IMDS `169.254.0.0/16` and credentials), and when `expected_ip` is provided requires `parsed.hostname == expected_ip`.
   - `parse_ssdp_igd_location()` and `parse_igd_control_url()` accept `expected_ip` and `probe_upnp_igd()` passes `expected_ip=gateway_ip` (falling back to the SSDP responder's IP when `gateway_ip` is omitted).
   - `build_upnp_port_mapping_soap()` quotes `service_type` with `xml.sax.saxutils.quoteattr()`.
3. **Diagnostics consistency & modal resilience**:
   - `_link_target_text("WAN", agg)` emits `t("WAN unreachable")` without prefixing a second `"WAN "`.
   - `_health_line()` uses `< -75` (`weak signal`) and `< -67` (`usable signal`) to match `_link_score()` and `roam-detection/spec.md`.
   - `_channel_hint()` filters by band (`2.4G` / `5G` / `6G`) when checking `(no AP heard)`.
   - `CompanionScreen` short-circuits `_content()` and mutating actions (`r`/`u`/`c`) when `DITING_COMPANION == "0"`.
   - `BonjourPoller._maybe_kick_active_probes()` prioritizes services with the oldest `last_seen` so >32 services all stay refreshed.
   - `EventsPanel` defaults `max_lines=200` (with `EventRing` retaining 1000) and restores `scroll_y` when scrolled up during back-dated inserts.
   - `mibeacon.py` decodes `0x1019` `val[0] == 2` as `door_open=True`, `door_timeout=True`.
