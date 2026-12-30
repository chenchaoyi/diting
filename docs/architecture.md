# diting Architecture & Surfaces Blueprint

> **Chinese mirror**: [`docs/zh/architecture.md`](zh/architecture.md). Any edit
> to either file MUST land with a matching edit to the other in the same PR.

`diting` is one listening-post product spanning **two repositories** and **six
surfaces**, backed by one core engine (`src/diting/`) and one versioned E2EE
wire contract (`src/diting/companion/protocol/`).

## 1. Repository Topology

| Repository | Visibility | Owns | Ships via |
|---|---|---|---|
| `chenchaoyi/diting` (`wifiscope`) | PUBLIC (MIT) | Python core, CLI, TUI, `diting daemon`, native macOS Swift app (`diting.app`, retiring `diting-tianer.app`), Cloudflare Worker Relay (`relay/`), canonical `companion-protocol` + shared BLE/OUI lookup tables | Git tag `vX.Y.Z` → `.github/workflows/release.yml` (arm64/x86_64 tarballs + universal2 bundle); manual `cd relay && npm run migrate:remote && npm run deploy` |
| `chenchaoyi/diting-mobile` | PRIVATE | Dual-environment Flutter companion (iOS/Android), vendored `protocol/` + shared `assets/` | Independent mobile release cadence (`scripts/deliver_ios.py` / App Store) |

Cross-repo sync is automated via `make sync-mobile` (`scripts/sync_protocol.py`)
and verified by `test/protocol/conformance_test.dart` in `diting-mobile`.

## 2. Six-Surface Ownership & Anti-Drift Boundaries

Every active OpenSpec proposal (`openspec/changes/<id>/proposal.md`) MUST carry
a `## Surfaces` section stating what it does on each of the six surfaces (or
explicitly marking `not applicable` with a reason).

| Surface | Primary Persona | Owns | Explicitly NOT Here |
|---|---|---|---|
| **CLI** (`diting <cmd> --json`) | AI Agents & scripts | Machine-readable snapshots, JSONL streaming, exit-code contracts, headless `checkup` / `analyze` / `troubleshoot` / `daemon` control | Interactive GUI prompts |
| **TUI** (`diting`) | Engineers | High-density 4-panel terminal instrument (BSSID grouping, channel crowding, raw BLE decoders, Bonjour TXT, live σ sparkline, keyboard drill-down) | 24×7 launchd ownership (auto-mutes own companion egress when `daemon` is active) |
| **Daemon** (`diting daemon`) | 24×7 unattended Mac sentinel | User-level macOS `launchd` service (`~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`), continuous sensing, E2EE companion push/sync/commands, rolling logs, atomic `~/.diting/daemon-status.json` (`0600`) | UI chrome; root privileges |
| **Menu Bar** (`diting.app`) | Everyday Mac operator | Lightweight native Swift `.accessory` menu bar popover (≤15 Swift files): ambient link/agent glance, daemon start/stop & login toggle, pairing QR, remote camera privacy toggle, TCC permission guidance, 1-click checkup / open TUI, notification click target; plus headless subcommands (`scan`, `ble-scan`, `camstream`, …) | Re-implementing TUI's dense BSSID/BLE tables or heavy multi-tab desktop windows |
| **Relay** (`relay/`) | Cross-network blind transport | Ciphertext store-and-forward, WebSocket real-time wake, APNs doorbell push, revoked-channel tombstones | Plaintext inspection, user accounts, SaaS paywalls |
| **Mobile** (`diting-mobile`) | Dual-environment portable companion | **Local** mode (phone sensors: BLE finder/anti-stalking, LAN sweep with same-network Mac ARP enrichment, Bonjour, Link+Radio/Outage/Speed) + **Remote** mode (paired Mac overview, full remote ARP devices, remote camera, remote checkup/WoL) + **Unified Notification Center** (cross-environment feed + multi-dimensional filters) | ARP-spoof blocking; opaque marketing security scores |

## 3. Desktop Evolution: `diting daemon` & `diting.app`

1. **Retiring `diting-tianer`**: The existing `helper/` Swift bundle already
   sets `LSUIElement=true`, ships `AppIcon.icns`, and owns Location, Bluetooth,
   Notifications, and Camera TCC grants. Merging the Menu Bar UI directly into
   this single bundle produces **`diting.app`** (display name `diting`,
   executable `diting-app`, bundle ID `dev.ccy.diting.desktop`).
   - Headless CLI subcommands (`scan`, `ble-scan`, `camstream`, `notify`, …)
     continue to run as short-lived subprocesses with zero single-instance lock.
   - Launching with no args / `--menubar` runs a single-instance menu bar
     popover consuming `~/.diting/daemon-status.json` via filesystem watcher
     (near-zero idle CPU) and invoking `diting <cmd> --json` only on explicit
     user actions.
   - Optional Developer ID signing keeps TCC grants intact across upgrades;
     open-source local builds retain ad-hoc fallback. `_helper.find_helper()`
     checks `diting.app` first and falls back to legacy `diting-tianer.app`
     during migration; `install.sh` / `diting update` gracefully stops the
     running menu bar, removes legacy `diting-tianer.app`, installs `diting.app`,
     and relaunches the menu bar if it was running.
2. **Daemon ↔ TUI Coexistence**: `diting daemon` holds `~/.diting/daemon.lock`.
   When an engineer launches the TUI while `daemon` is active, the TUI detects
   the lock, suppresses duplicate companion pushing/command polling, and shows
   `daemon: active` in the subtitle.

## 4. Mobile Dual-Environment & Unified Notification Center

- **Global top switcher (`Local | Remote`)**: Cleanly flips the entire workspace
  between the phone's current network and the paired Mac's network.
- **Adaptive 4 + 4 bottom tab bar** (zero greyed-out tabs):
  - **Local**: `BLE` · `Devices (LAN)` · `Services (Bonjour)` · `Link` (folding
    `Radio` cellular/interface status into Link's top card).
  - **Remote**: `Overview` · `Devices` · `Camera` · `Security`.
- **Cross-network LAN visibility**: `diting-mobile` persists the paired Mac's
  `lan_snapshot` so users at the office or on 5G can inspect home devices under
  `Remote → Devices`, while same-network visits continue to enrich `Local →
  Devices` automatically.
- **Unified Notification Center (`EventsDrawer`)**: Always environment-agnostic
  (defaults to `All` chronological feed with `[Local]` / `[Remote]` origin
  badges), with combinable filters (origin `All / Local / Remote`, `Alerts
  only`, category chips, time window, full-text search) and direct
  cross-environment actions from `EventDetailSheet`.

## 5. Companion Protocol v4 Evolution

Additive, strictly E2EE-sealed extensions owned in
`src/diting/companion/protocol/` and synced via `make sync-mobile`:

- **Silent telemetry events (Desktop → Mobile)**: `desktop_status` (heartbeat +
  link/scene/counts/camera), `checkup_result`, `command_ack`, and optional
  `alias` / `trust_state` on `lan_snapshot` hosts.
- **Sealed control commands (Mobile → Desktop)**: `lan.refresh`, `lan.wol`
  (strict unicast MAC check), `device.alias`, `checkup.run`, and `lan.port_scan`
  (strictly restricted to desktop's active private LAN subnet).

## 6. Phased Delivery Roadmap

1. **Stage 0 — Architecture & Workflow Hardening (both repos)**: Canonical
   architecture docs, updated OpenSpec/release/testing workflow, `## Surfaces`
   CI gate, bug-to-guard + class-wide sweep discipline, structured Release Test
   Report gate, `make sync-mobile`.
2. **Stage 1 — `diting-mobile` Dual-Environment + Unified Notification Center**:
   Global switcher, 4+4 adaptive tab bar, persistent cross-network remote LAN
   list, unified multi-filter `EventsDrawer`.
3. **Stage 2 — Companion Protocol v4 + Desktop Interactive Parity**:
   `desktop_status` / `checkup_result` / `command_ack` + remote commands,
   desktop `LANDetailScreen` actions (port scan / ping / WoL / alias / trust),
   desktop `Outage Log`.
4. **Stage 3 — `diting daemon` + `diting.app` Menu Bar + Mobile Depth**:
   `launchd` daemon, unified `diting.app` menu bar (retiring `diting-tianer`),
   Developer ID signing option, mobile anti-stalking (`follows_you`), Speed Test
   / Bufferbloat / Wi-Fi SweetSpot.
