# Design — Actionable Menu Bar, Paired Peer Identity & Unified History

## 1. Live Daemon Inventory Cache & Home Subnet Scoping
- `diting daemon` writes `~/.diting/daemon-inventory.json` (`0o600` via `atomic_write_text`) alongside `daemon-status.json`, storing `updated_at`, `ssid`, `bssid`, `gateway_ip`, `subnet`, `lan_hosts`, and `ble_devices`.
- `_analyze_familiarity_devices` in `weekly_report.py` consults `active_subnet` and live `active_lan_macs` when available:
  - In `home` scene, LAN familiarity entries whose `last_ip` is outside `active_subnet` (or legacy unattributed entries lacking `scenes_seen` and `last_ssid` that have never appeared on the current subnet) do not inflate home `unconfirmed_lan_count`.
  - Computes both `active_unconfirmed_lan_count` (currently online unconfirmed LAN hosts) and 7-day home `unconfirmed_lan_count`.
- `run_room_checkup` reads `daemon-inventory.json` when `< 30s` fresh and matching the live `(ssid, gateway_ip)`, unioning warm `LANHost` (by MAC/IP) and `BLEDevice` (by identifier) records with its active scan results so checkup never reports `0 BLE` or misses sleeping smartphones while the daemon is active.

## 2. E2E-Encrypted Companion Peer Identity (`companion.hello`)
- `CONTROL_COMMANDS` in `src/diting/companion/protocol/messages.py` adds `"companion.hello"`.
- Mobile seals `{cmd: "companion.hello", cmd_id, exp, args: {peer_id, device_name, device_model, platform, os_version, app_version}}` under the shared XSalsa20-Poly1305 channel key. `apply_control_command` also extracts optional `args["_client"]` from any control command for opportunistic peer refresh.
- Desktop persists decrypted peer records in channel-scoped sibling file `diting-companion.peers.json` (`0o600`, max 8 peers sorted by `last_seen` desc, purged automatically on `unpair` or channel rotation) so concurrent `camera_enabled` edits on `diting-companion.json` never race.

## 3. Unified Historical Activity Engine (`src/diting/history_log.py`)
- Tail-reads `~/.diting/diting-outages.jsonl` (filtered via `_split_isolated_router_artifacts` unless `raw=True`) and `~/.diting/logs/daemon-events.jsonl` (+ `.1` rollover), deduplicates overlapping `loss_burst` events already represented by sustained `OutageRecord` rows, and suppresses anonymous ephemeral BLE sightings.
- Maps events into four user-facing categories (`outages`, `network`, `devices`, `security`) with localized titles, subtitles, structured `detail` maps, and optional `device_key` for 1-click device trust.
- Serves `diting history` CLI (`--json`, `--markdown`, human text), Menu Bar `History` drawer (`diting history --since ... --json`), and `DitingApp` startup `EventRing` seeding.

## 4. Menu Bar Single-Drawer Accordion & Actionable UI (`MenuBarPopoverView.swift`)
- Maintains `408 pt` popover width with an enum-backed single active drawer (`none` | `devices` | `history` | `pairing` | `checkup`) so expanding any section automatically collapses sibling drawers and bounds vertical height (`maxHeight: 240 pt` internal scroll).
- **Device Review**: `diting devices list --json` loads online + 7d home devices; row buttons invoke `diting devices trust/flag/trust-active --json` and refresh `MenuSnapshot` immediately.
- **Actionable Checkup**: `CheckupReportSnapshot` parses full `upnp_mappings` (`CheckupUpnpRuleItem`), `open_ports`, `risky_ports`, `nat_pmp_external_ip`, and `dns_hijack_ips`, joins UPnP `internal_client` IPs against known LAN labels, renders localized `Next Steps` (`To-Do`) checklists per plane/exposure, and validates `gatewayIP` is RFC1918 IPv4 before enabling `Open Router Admin ↗`.
