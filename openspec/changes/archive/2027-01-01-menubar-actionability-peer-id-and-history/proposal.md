# Proposal — Actionable Menu Bar Drill-Downs, Paired Peer Identity & Historical Activity Logs

## Why

Live desktop usage exposed five product gaps in `diting.app` Menu Bar and companion CLI/TUI workflows:
1. **Unconfirmed device dead-end (`45 unconfirmed`)**: The warning pill and 7-day unconfirmed rows offer zero drill-down, explanation, or confirmation actions, and legacy pre-`v3.2.2` LAN records without `scenes_seen`/`last_ssid` inflate home unconfirmed counts across subnets.
2. **Security Checkup dead-end (`MED 192.168.3.1 — UPnP IGD has 7 active port-forwarding rule(s)`)**: Finding cards omit concrete rule/port tables and next-step (`To-Do`) remediation guidance, and short standalone checkup polls miss sleeping LAN hosts and slow-interval BLE beacons already tracked by `diting daemon`.
3. **Opaque outage count & `Copy 7d` copy**: `Outages N (ISP · GW · Wi-Fi)` cannot be expanded to inspect individual outage timestamps/durations/causes, `diting outages` lacks `weekly_report` CoPP/commute filtering parity, and `"Copy 7d"` does not communicate that it exports a 7-day Markdown report.
4. **Anonymous companion pairing (`Paired · diting-relay.ccy.dev`)**: Desktop cannot distinguish a newly minted QR awaiting its first scan from an actively paired phone, nor display which phone model, OS, or `diting-mobile` version is paired.
5. **Missing historical activity viewer**: Although `diting daemon` records 24×7 JSONL events and outages on disk, the Menu Bar lacks an activity/log viewer and TUI `Events` (`e`) launches with an empty in-memory ring.

## What Changes

- **Closed-loop Device Governance (`diting devices` + Menu Bar Device Review Drawer + Live Inventory Scoping)**:
  - `diting daemon` writes `0o600` `~/.diting/daemon-inventory.json` (`ssid`, `subnet`, `gateway_ip`, live `lan_hosts`, live `ble_devices`).
  - `diting devices` (`list`, `trust`, `flag`, `reset`, `trust-active`, `--unconfirmed`, `--active`, `--alias`, `--json`) manages `FamiliarityStore` device trust and home subnet scoping.
  - Menu Bar `unconfirmed` badge and preview rows open an inline **Device Review** drawer with To-Do guidance, `Unconfirmed` / `Online` / `Suspicious` tabs, 1-click `Confirm` / `Flag`, and 2-step `Confirm Online` baseline action.
- **Actionable Security Checkup & Warm Daemon Fusion**:
  - `run_room_checkup` fuses fresh `< 30s` `daemon-inventory.json` LAN + BLE snapshots on matching SSID/gateway so checkups inspect all warm LAN/BLE devices.
  - Menu Bar Checkup parses full `gateway_audit.upnp_mappings`, `risky_ports`, `nat_pmp_external_ip`, and `dns_hijack_ips`, renders host-enriched UPnP forwarding rules and per-plane `Next Steps (To-Do)` playbooks, and provides contextual actions (`Open Router Admin ↗`, `Confirm Known`, `Copy Details`).
- **Outage Timeline Drill-Down & Clear 7-Day Report Export**:
  - `diting outages` shares `_split_isolated_router_artifacts` filtering (`--raw` opt-in for unfiltered records).
  - Clicking `Outages N (...) ▾` in Menu Bar opens the inline **History** drawer filtered to `Outages` (`7d`), daily stability bars surface per-day tooltips, and `"Copy 7d"` becomes `"Copy 7d Report"` / `"复制 7 天报告"` with clear feedback.
- **End-to-End Encrypted Companion Peer Identity (`companion.hello`)**:
  - Adds `"companion.hello"` to `companion-protocol` sealed `CONTROL_COMMANDS` (plus optional `args._client` extraction), storing decrypted peer metadata (`peer_id`, `device_name`, `device_model`, `platform`, `os_version`, `app_version`, `first_seen`, `last_seen`) in channel-scoped `0o600` `diting-companion.peers.json` (zero plaintext exposed to the blind relay).
  - Menu Bar and `diting companion status` distinguish `Awaiting phone scan` from active paired peers (`<Model> · v<ver> · active <ago>`) and list paired phones inside the Companion drawer.
- **Unified Historical Activity (`diting history` + Menu Bar History Drawer + TUI Pre-Seeding)**:
  - Adds `diting history` (`--since`, `--category`, `--search`, `--limit`, `--markdown`, `--json`) merging `OutageStore` and `daemon-events.jsonl` into high-signal chronological activity entries.
  - Adds an inline **History** drawer (`All` / `Outages` / `Network` / `Devices` / `Security`, `24h` / `7d`, search, expandable technical details, Markdown copy) to `diting.app` Menu Bar, and pre-seeds `DitingApp._events_ring` from recent daemon logs on live TUI launch.

## Surfaces

- **CLI**: Adds `diting devices` and `diting history`, aligns `diting outages` artifact filtering (`--raw`), and adds `peers` / `awaiting_peer` to `diting companion status [--json]`.
- **TUI**: Pre-seeds `EventRing` on live startup from recent `~/.diting/logs/daemon-events.jsonl` high-signal events.
- **Daemon**: Persists `0o600` `daemon-inventory.json`, records decrypted `companion.hello` / `_client` peer identity into `0o600` `diting-companion.peers.json`, and supplies warm LAN/BLE inventory to checkups.
- **Menu Bar**: Adds single-drawer accordion with inline Device Review, Activity & Outage History, Actionable Checkup (UPnP rules + To-Do playbooks + `Open Router Admin ↗`), Paired Peer Identity, daily bar tooltips, and `Copy 7d Report`.
- **Relay**: Unchanged blind zero-knowledge relay (`companion.hello` rides existing XSalsa20-Poly1305 `/command` and WebSocket `{kind: "command"}` envelopes).
- **Mobile**: Paired with `diting-mobile` change `companion-peer-hello-identity` (re-vendors `companion-protocol` and dispatches sealed `companion.hello` with iOS hardware model & app version).

## Non-goals

- Modifying router UPnP or firewall settings automatically (all gateway audits remain strictly read-only; router administration opens the user's browser to the local RFC1918 gateway).
- Exposing any mobile device identifier, model, or app version in plaintext to the Cloudflare relay or APNs payload.
