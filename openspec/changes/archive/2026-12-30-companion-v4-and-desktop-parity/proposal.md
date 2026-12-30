# Proposal: Companion Protocol v4, Desktop LAN Actions & Outage Log (Stage 2)

## Why

Stage 1 established the dual-environment mobile shell (`Local | Remote`) and unified notification center in `diting-mobile`, consuming existing v3 `lan_snapshot` payloads. To make the paired Mac a genuinely interactive remote agent and bring the desktop TUI/CLI to feature parity with mobile's LAN diagnostics:

1. **Companion Protocol v4** adds three silent desktop→mobile telemetry events (`desktop_status`, `checkup_result`, `command_ack`) and five strictly-bounded mobile→desktop sealed control commands (`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, `lan.port_scan`) plus optional `alias` / `trust_state` fields on `lan_snapshot` hosts.
2. **Desktop Interactive Parity** upgrades `FamiliarityStore` with persisted device aliases & tri-state trust (`confirmed` / `unconfirmed` / `suspicious`), introduces a shared fail-closed `lan_actions` module (Quick Ping, subnet-gated Common Port Scan, unicast-validated Wake-on-LAN), and exposes those actions directly inside the TUI's `LANDetailScreen`.
3. **Desktop Outage Log** records sustained gateway/WAN/link outage intervals (start, recovery, duration, target, cause, peak loss %) to a bounded `0600` JSONL log and exposes `diting outages [--json] [--days N]` for engineers and AI agents.

## Surfaces

- **CLI (`wifiscope`)**: Adds `diting outages [--json] [--days N]` subcommand registered in `cli/registry.py` (with `--json` and capabilities manifest entry).
- **TUI (`wifiscope`)**: Enhances `LANDetailScreen` with interactive Quick Ping (`p`), Common Port Scan (`s`), Wake-on-LAN (`w`), and Trust-state cycle (`t`) plus displayed alias/trust metadata; feeds `OutageTracker` from live latency/link events and publishes `desktop_status` / handles v4 remote commands when paired.
- **Daemon (`diting daemon`)**: Not yet introduced (scheduled for Stage 3); `OutageTracker` and v4 command handlers live in reusable core modules (`outage_log.py`, `lan_actions.py`, `companion/runtime.py`) so Stage 3's daemon reuses them without duplication.
- **Menu Bar (`diting.app`)**: Not yet introduced (scheduled for Stage 3).
- **Relay (`wifiscope/relay/`)**: Updates `SUPPORTED_VERSIONS` in `relay/src/index.js` and `relay/src/channel_hub.js` from `{1, 2, 3}` to `{1, 2, 3, 4}` (zero schema/DB migration required; remains 100% blind ciphertext store-and-forward).
- **Mobile (`diting-mobile`)**: Synced via `make sync-mobile` in paired Stage 2B PR — updates vendored `protocol/` artifacts to v4, decodes `desktop_status` / `checkup_result` / `command_ack`, and wires one-tap remote actions (`Refresh LAN`, `Run Checkup`, `Wake-on-LAN`, `Remote Port Scan`, `Sync Alias/Trust`) into `Remote` tabs.

## Impact

- Canonical protocol artifacts under `src/diting/companion/protocol/` regenerated at `v4` with backward-compatible per-event minimum versions (v1/v2/v3 events keep their existing envelope versions; only new v4 silent events stamp `v=4`).
- Strictly fail-closed safety invariants: `lan.wol` rejects broadcast/multicast/zero/malformed MACs; `lan.port_scan` rejects any IP outside the desktop's active private RFC1918 `/24` LAN subnet.
- Zero breaking changes to existing JSONL event schemas or CLI commands.
