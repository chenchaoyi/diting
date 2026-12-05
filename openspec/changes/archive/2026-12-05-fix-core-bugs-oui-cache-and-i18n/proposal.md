# Proposal: Fix core P0 functional bugs, OUI/UUID caching & deduplication, i18n gaps, and splash latency

## Why

The desktop audit surfaced seven high-impact P0/P1 defects in core runtime loops, keyboard interaction, identity tracking, and startup/render efficiency:

1. **`latency_spike` dead code (`W-P0-4`)**: `LatencyPoller._record()` created a `replace()` copy stamped with `mono`, while `_probe_loop()` enqueued the original unstamped `LatencySample`. Consumers (`capture.py`, `tui.py`) checked `sample is spike`, which was unconditionally `False`.
2. **Modal keybinding hijacking (`W-P0-5`)**: `DitingApp.BINDINGS` marks `up`, `down`, and `enter,i` as `priority=True`, but `DitingApp.check_action()` only gated `toggle_zoom`/`unzoom` on `self.screen is self.screen_stack[0]`. Modals (`HelpScreen`, `BasicsScreen`, `EventsScreen`, detail modals) could not scroll with arrow keys, `Enter` inside `EventsScreen` opened a Wi-Fi detail modal on top, and pressing `i` inside a detail modal stacked modals indefinitely.
3. **`FamiliarityStore` anonymous Apple collapse & TZ day split (`W-P0-6`)**: `familiarity_key("ble", ...)` matched `vendor_id is not None or name`, collapsing every anonymous Apple Continuity device into `ble:vn:76/` so strangers became `habitual` after 3 days; `_aware()` preserved UTC on aware timestamps so UTC-stamped BLE/Bonjour/LAN sightings bucketed on UTC dates while naive Wi-Fi sightings bucketed on local dates.
4. **Wrong mDNS meta-query domain (`W-P0-7`)**: `BonjourPoller.send_meta_query()` queried `_services._dns-sd._meta._tcp.local.` instead of the RFC 6763 §9 `_services._dns-sd._udp.local.` browse domain.
5. **Uncached & duplicated OUI/UUID JSON reads (`W-P1-1`)**: `load_wifi_ouis()`, `load_ouis()`, `load_gatt_services()`, and `load_member_uuids()` re-read and parsed JSON from disk on every call (including 1.58 MB per AP lookup), and `bluetooth_ouis*.json` duplicated `wifi_ouis*.json` byte-for-byte (2.37 MB wasted).
6. **Missing ZH translations (`W-P1-5`)**: 21 `t()` keys in `src/diting/tui.py` lacked ZH catalog entries, and the AST guard in `tests/test_i18n.py` only checked `cli.py` and `analyze.py`.
7. **Splash CJK truncation & startup sleep (`W-P1-5`)**: `splash.py` truncated narrow status lines with `len()`/`[:width]` instead of cell width, and slept unconditionally for `0.25s` per step (0.75s wasted on every launch).

## What Changes

- Return the `mono`-stamped `LatencySample` from `LatencyPoller._record()` and enqueue it; compare `spike == sample` in `capture.py` and `tui.py`.
- Gate default-screen actions in `DitingApp.check_action()` when a modal is active (`self.screen is not self.screen_stack[0]`).
- Require non-empty `name` for `ble:vn:` in `familiarity_key()`, return `None` for anonymous Apple (`vendor_id == 0x004C`, no `name`, no `service_data_id`), and normalize `_aware()` to local timezone (`dt.astimezone()`).
- Fix `BonjourPoller.send_meta_query()` to query `_services._dns-sd._udp.local.`.
- Add stat-keyed `@lru_cache` loaders for OUI / GATT / member-UUID JSON tables, point `ble.py` at the canonical `wifi_ouis*.json` files, remove the 3 duplicate `bluetooth_ouis*.json` files, and update `scripts/refresh_ouis.py`.
- Add all 21 missing ZH catalog translations in `src/diting/i18n.py` and expand the AST guard in `tests/test_i18n.py` across every `.py` file under `src/diting/`.
- Use cell-aware truncation (`fit_cells`) in `splash.py` Tier B and remove the artificial per-step sleep in Tier A.

## Surfaces

- **Desktop (Python)**: `src/diting/latency.py`, `src/diting/capture.py`, `src/diting/tui.py`, `src/diting/familiarity.py`, `src/diting/mdns.py`, `src/diting/ble.py`, `src/diting/network.py`, `src/diting/i18n.py`, `src/diting/splash.py`, `src/diting/data/`, `scripts/refresh_ouis.py`.
- **Helper (Swift)**: Unchanged.
- **Relay (CF Worker)**: Unchanged.
- **Mobile (`diting-mobile`)**: Unchanged.

## Non-goals

- High-frequency poller / `ipconfig` / `netstat` event-loop optimization (Phase 2).
- `tui.py` monolith split (Phase 3).
