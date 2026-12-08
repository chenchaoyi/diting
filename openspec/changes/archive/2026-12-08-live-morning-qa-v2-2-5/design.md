# Design: Live Morning Self-Test Fixes & Polish (`v2.2.5`)

## Decisions

### 1. Single consolidated `session start` census fold
- `_fold_at_launch_census(grouped)` collects all `(rep, count, latest)` triples where `isinstance(rep, BLEDeviceSeenEvent) and rep.at_launch`.
- If the combined `total >= 2`, emit all non-census items in their existing order and insert one `_CensusFold(census_triples, total)` at the position of the final census item (the bottom of the newest-first list). If `total < 2`, pass the single item through unchanged.

### 2. Chronological `EventsPanel`
- Track `(ts_epoch: float, seq: int, line: Text)` in a bounded `collections.deque(maxlen=max_lines)` on `EventsPanel`.
- When a new event's `ts_epoch >= last_ts_epoch` (normal path), append and call `self.write(line)` in O(1).
- When a backdated event arrives (`ts_epoch < last_ts_epoch`), insert in `(ts_epoch, seq)` order and redraw the `RichLog` from the deque so the bottom strip never shows reversed timestamps.

### 3. Rotating-ID precision & familiarity hygiene
- `_looks_like_rotating_id(name)` skips names matched by `lookup_name_vendor(name)` or `<prefix>_<hex>` hardware serial shapes (`^[A-Za-z][A-Za-z0-9]{1,15}_[0-9a-fA-F]{4,16}$`), and only fires on `is_ephemeral_token_name(name)` or pure ≥16-char high-entropy/hex tokens.
- `familiarity_key("ble", ...)` ignores `name` when `is_ephemeral_token_name(name)` is true so rotating app tokens do not create disposable `"first_time"` records.

### 4. Reachable-gateway LAN fallback
- In `LANInventoryPoller._merge_arp_into_state()`, after merging ARP triples: if `router_ip` is set and no existing host in `self._state` (excluding self) has `ip == router_ip`, check `_unpack_sweep_entry(sweep_results.get(router_ip))`. If reachable, store a gateway `LANHost` under synthetic key `f"gw:{router_ip}"` with `mac="—"`, `is_gateway=True`, `device_class="router"`, and the measured `last_rtt_ms`/`ttl`. If a real ARP entry for `router_ip` appears later, remove `f"gw:{router_ip}"`.

### 5. CLI JSON, Replay & ZH localization
- `diting companion status --json` prints a safe JSON object (`paired`, and when paired: `channel`, `relay_url`, `last_seq`, `camera_enabled` — never `secretbox_key`).
- `replay_cmd._summarize_event()` formats `link_sample` and `scan_summary` concisely and substitutes `device_type`/`device_class`/`vendor` when a BLE `name` is an ephemeral token.
- `troubleshoot_cmd._render_human()` translates `source`, check `name`, and structured `summary` strings via regex/catalog lookup while leaving `--json` untouched English.
- `analysis/render.py` translates `location` permission values (`granted`/`denied`/`not_determined`/`unknown`) under ZH.
