# Design: Companion Protocol v4, Desktop LAN Actions & Outage Log

## 1. Companion Protocol v4 (Backward-Compatible Additive Bump)

- `PROTOCOL_VERSION = 4`, `SUPPORTED_VERSIONS = frozenset({1, 2, 3, 4})`.
- `EVENT_MIN_VERSION`: retains `{"insight": 2}` and adds `{"desktop_status": 4, "checkup_result": 4, "command_ack": 4}`. Existing v1/v2/v3 events remain decodable by older clients without a flag-day break.
- `HEADER_TYPES`: adds `desktop_status`, `checkup_result`, `command_ack` (silent sync-only payloads; never fire APNs doorbell pushes and never pollute the user event timeline).
- `messages.py`: adds `CONTROL_COMMANDS = frozenset({"lan.refresh", "lan.wol", "device.alias", "checkup.run", "lan.port_scan"})` to `ALLOWED_COMMANDS`.
- `relay/src/index.js` & `relay/src/channel_hub.js`: update `SUPPORTED_VERSIONS = new Set([1, 2, 3, 4])` so relay and desktop stay strictly aligned.

## 2. Fail-Closed Shared LAN Actions (`src/diting/lan_actions.py`)

Shared by TUI `LANDetailScreen` and remote companion command handlers:
- `parse_unicast_mac(mac)` / `build_wol_packet(mac)` / `send_wol(mac)`: validates 6-octet hex MAC, rejects `00:00:00:00:00:00`, `ff:ff:ff:ff:ff:ff`, and any multicast MAC (`octets[0] & 1 == 1`). Builds the standard 102-byte magic packet (`0xFF * 6 + mac_bytes * 16`).
- `is_ip_in_active_private_lan(target_ip, active_subnet_or_gateway)`: verifies `target_ip` is an IPv4 private RFC1918 address (`ip.is_private and not ip.is_loopback and not ip.is_link_local and not ip.is_multicast`) AND falls inside the desktop's active `/24` network (derived from `active_subnet_or_gateway`). Never allows scanning public, loopback, link-local, or foreign-subnet IPs.
- `scan_common_ports(ip, *, allowed_subnet, ports=COMMON_LAN_PORTS, timeout=0.4)`: bounded concurrent TCP connect scan (`asyncio.Semaphore(16)`) returning open `(port, service_name)` pairs; raises `ValueError` if `is_ip_in_active_private_lan` fails.
- `quick_ping(ip, *, count=3, timeout_ms=1000)`: runs `/sbin/ping -c <count> -W <timeout_ms> <ip>` via `create_subprocess_exec` (never a shell), returning `(ok_count, total, avg_ms)`.

## 3. FamiliarityStore Aliases & Tri-State Trust

- Extend `_Record` with optional `alias: str | None = None` and `trust_state: str | None = None` (`"confirmed" | "unconfirmed" | "suspicious"`).
- Backward compatible: existing records with `trusted: True` read as `trust_state == "confirmed"`; `set_trust_state(key, "confirmed")` sets both `trusted=True` and `trust_state="confirmed"`, while `"unconfirmed"` / `"suspicious"` sets `trusted=False` and persists `trust_state`.
- `_prune` pins records with a non-empty `alias` or non-null `trust_state` (just like `trusted` and active mutes).
- `build_lan_snapshot_payload(..., familiarity=store)` attaches `alias` and `trust_state` to each host entry when present.

## 4. Outage Log (`src/diting/outage_log.py` & `diting outages`)

- `OutageTracker`: pure state machine driven by `LatencySample` (`router` / `wan`) and `LinkStateEvent` (`associated` / `disassociated`).
  - Opens an outage on `disassociated` or after `loss_threshold` (default 3) consecutive losses on a target (`router` or `wan`).
  - Closes the outage on the first successful sample (or `associated` link recovery), computing `duration_s`, `peak_loss_pct`, and writing a JSONL record (`0600`, bounded to `max_entries=500`).
- `diting outages [--json] [--days N]`: reads `~/.config/diting/diting-outages.jsonl` (or `DITING_OUTAGE_LOG`), filters by trailing `days`, computes uptime summary & outage table / JSON payload.
