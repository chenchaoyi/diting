<sub>**English** · [中文](zh/architecture.md)</sub>

# diting Architecture & Six-Surface Blueprint

> **Chinese mirror**: [`docs/zh/architecture.md`](zh/architecture.md). Any edit
> to either file MUST land with a matching edit to the other in the same PR.

`diting` is one wireless and local-network listening-post product spanning **two
repositories** and **six coordinated surfaces**, backed by one Python + Swift
desktop engine (`src/diting/` + `helper/`) and one versioned end-to-end-encrypted
wire contract (`src/diting/companion/protocol/`).

## 1. Repository & Distribution Topology

| Repository | Visibility | Owns | Ships via |
|---|---|---|---|
| `chenchaoyi/diting` (`wifiscope`) | PUBLIC (MIT) | Python sensing/analysis engine, CLI, TUI, `diting daemon`, native macOS Menu Bar & TCC app (`diting.app`), Cloudflare Worker + Durable Object + D1 Relay (`relay/`), canonical `companion-protocol` + shared BLE/OUI data tables | Git tag `vX.Y.Z` → `.github/workflows/release.yml` (Developer ID signed + Apple-notarized/stapled arm64 & x86_64 tarballs + universal2 `diting.app` + automatic `chenchaoyi/homebrew-tap` Cask update); short installers `https://ccy.dev/diting/install` & `https://ccy.pub/diting/install`; manual `cd relay && npm run migrate:remote && npm run deploy` (`https://diting-relay.ccy.dev`) |
| `chenchaoyi/diting-mobile` | PRIVATE | Dual-environment Flutter companion (iOS / Android), iOS Notification Service Extension (`opaque` E2EE push decryption), vendored `protocol/` + shared `assets/` | Independent mobile release cadence (`scripts/deliver_ios.py` / Ad Hoc OTA / App Store) |

Cross-repo wire-contract synchronization runs via `make sync-mobile`
(`scripts/sync_protocol.py`) and is enforced by `./scripts/check-design.sh`
(desktop) and `test/protocol/conformance_test.dart` (mobile).

## 2. Six-Surface Ownership & Anti-Drift Boundaries

Every behaviour-affecting OpenSpec proposal (`openspec/changes/<id>/proposal.md`)
MUST carry a `## Surfaces` section stating its impact across all six surfaces
(or explicitly marking `not applicable` with a reason).

| Surface | Primary Persona | Owns | Explicitly NOT Here |
|---|---|---|---|
| **CLI** (`diting <cmd> --json`) | AI Agents & scripts | Self-describing `capabilities --json` manifest, 19 canonical verbs, pure-JSON `stdout` snapshots, canonical JSONL streaming, headless `checkup` / `troubleshoot` / `outages` / `history` / `devices` / `notify` / `report` / `daemon` / `companion` control, deterministic exit codes (`0` / `1` / `2`) | Interactive GUI modals or unstructured tracebacks |
| **TUI** (`diting`) | Engineers at a terminal | High-density 4-panel terminal instrument (physical AP grouping, channel load, BLE decoders, Bonjour TXT, interactive LAN host actions, live σ sparkline, `w` 7-day weekly report modal) | 24x7 `launchd` residency (automatically detects `daemon.lock` and mutes duplicate companion egress + outage writes) |
| **Daemon** (`diting daemon`) | 24x7 unattended Mac sentinel | User-level macOS `launchd` service (`~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`), continuous LAN/link/outage sensing, 7-day stability & newcomer dwell rollups, hot-reloaded `~/.config/diting/notifications.json` filtering, E2EE companion push & inbound command execution, atomic `~/.diting/daemon-status.json` (`0600`) | UI chrome; `sudo` / root privileges |
| **Menu Bar** (`diting.app`) | Everyday Mac operator | Calm monochrome-first SwiftUI `.accessory` popover (`dev.ccy.diting.desktop`, ≤15 Swift files): plain-language Wi-Fi/internet verdict, single quiet metrics strip, inline notification & startup controls, notification-click deep-links into Device Review / History / Checkup drawers, 7-day stability summary, inline QR phone pairing & peer identity, TCC onboarding, and headless sensor subcommands (`scan`, `connection`, `ble-scan`, `camstream`, `notify`, …) | Duplicating TUI's dense 130-column BSSID/BLE tables, rainbow badge soup, or heavy multi-window desktop chrome |
| **Relay** (`relay/` @ `diting-relay.ccy.dev`) | Cross-network blind transport | Ciphertext store-and-forward (D1), real-time Durable Object WebSocket push (`ChannelHub`), zero-PII per-device push preference & cooldown filtering (`push_devices.prefs_json`), content-free `opaque` APNs doorbell delivery with channel collapse IDs, `403 channel revoked` unpaired-channel tombstones | Plaintext inspection, secretbox keys, user accounts, SaaS paywalls |
| **Mobile** (`diting-mobile`) | Dual-environment portable companion | **Local** workspace (phone BLE proximity radar + `follows_you` anti-stalking, LAN sweep fused with same-network Mac ARP, Bonjour, Link + Radio / Speed & Bufferbloat / Wi-Fi SweetSpot) + **Remote** workspace (paired Mac live overview, 7-day weekly insights card, persistent cross-network home LAN inventory, remote checkup / WoL / port probe / alias & trust, opt-in live camera) + **Unified Notification Center** (`All / Local / Remote` + multi-filter inbox) | ARP-spoof network blocking; opaque black-box security scores |

## 3. Unified Desktop Runtime: `diting daemon` & `diting.app`

1. **Single signed bundle (`diting.app`)**:
   - Retires standalone `diting-tianer.app` while maintaining seamless fallback in `_helper.find_helper()` for legacy installations.
   - Launched with no CLI subcommand (or `--menubar`), `diting-app` acquires an exclusive `flock` on `~/.diting/menubar.lock` and runs the `.accessory` Menu Bar popover watching `~/.diting/daemon-status.json` via filesystem events (near-zero idle CPU).
   - Launched with a sensor subcommand (`scan`, `connection`, `associate`, `ble-scan`, `camsnap`, `camstream`, `notify`, `*-status`), `diting-app` bypasses the Menu Bar lock and runs headlessly so multiple CLI/TUI/Daemon probes execute concurrently.
   - Official releases are signed with an Apple Developer ID Application identity (`Team 2337SY8FRT`) under Hardened Runtime and notarized + stapled by Apple, anchoring Location, Bluetooth, Camera, and Notification TCC grants to the stable Team Designated Requirement across upgrades.
2. **Daemon ↔ TUI Coexistence**:
   - `diting daemon` verifies PID + `lstart` process identity in `~/.diting/daemon.lock` (preventing stale PID reuse).
   - When an engineer opens `diting` TUI alongside a running daemon, the TUI shows `daemon: active` in the header and yields companion relay sequence numbers (`.seq`), inbound command polling, and `~/.diting/diting-outages.jsonl` writes to the daemon.

## 4. Dual-Environment Mobile & Unified Notification Center

- **Global top environment switcher (`Local | Remote`)**: cleanly flips the active workspace between the phone's local radio interfaces and the paired Mac's home network.
- **Adaptive 4 + 4 bottom navigation** (zero disabled tabs):
  - **Local**: `BLE` · `Devices (LAN)` · `Services (Bonjour)` · `Link` (integrating cellular/interface telemetry, outage history, speed/bufferbloat, and room sweet-spot mapping).
  - **Remote**: `Overview` (live link + 7-day weekly stability & newcomer card) · `Devices` (persistent cross-network Mac ARP inventory) · `Camera` · `Security` (remote `checkup` & gateway audit).
- **Unified Notification Center (`EventsDrawer`)**: remains cross-environment at all times (`[Local]` and `[Remote]` origin chips in one timeline) with combinable origin, `Alerts only`, category, time-window, and full-text filters, plus on-device iOS NSE decryption for background `opaque` APNs pushes.

## 5. Companion Protocol (`companion-protocol` v4)

Owned canonically in `src/diting/companion/protocol/` and sealed end-to-end with libsodium XSalsa20-Poly1305 (`secretbox`):

- **Desktop → Mobile sealed events**: salience-gated wireless/LAN/link anomalies, `lan_snapshot` (including host `alias` and `trust_state`), `desktop_status` (link, scene, device counts, camera opt-in, `notification_prefs`, and 7-day weekly health summary), `checkup_result` (camera, tracker, and UPnP/NAT-PMP/DNS gateway audit with plain-language `findings_detail`), `command_ack`, and `camera_frame` / `camera_session`.
- **Mobile → Desktop sealed control commands**: `companion.hello`, `lan.refresh`, `lan.wol` (strict unicast MAC validation), `device.alias` (alias + trust state), `checkup.run`, `lan.port_scan` (strictly pinned to the desktop's active private RFC 1918 subnet), `notifications.configure` (syncs alert mode, snooze, cooldown, and category prefs upstream to Mac), and `camera.snapshot` / `camera.start` / `camera.stop` / `camera.heartbeat` / `camera.quality`.

## 6. Delivered Architecture Milestones

- **Stage 0 — Architecture & SDD Guardrails**: Six-surface OpenSpec `## Surfaces` gate, Bug-to-Guard class-wide sweep policy, structured Release Test Report gate, `make sync-mobile`.
- **Stage 1 — Mobile Dual-Environment & Unified Inbox**: `Local | Remote` workspace switcher, 4+4 adaptive tab bar, persistent cross-network remote LAN inventory, multi-filter `EventsDrawer`.
- **Stage 2 — Protocol v4, Gateway Audit & Interactive LAN**: `desktop_status` / `checkup_result` / `command_ack` + 5 remote control commands, UPnP/NAT-PMP/DNS router security audit, interactive desktop `LANDetailScreen` actions, `diting outages`.
- **Stage 3 — `diting daemon`, `diting.app` Menu Bar & Mobile Depth**: User-level `launchd` sentinel, unified 5-zone SwiftUI `diting.app` Menu Bar with inline QR pairing, mobile `follows_you` anti-stalking, Speed/Bufferbloat & Wi-Fi SweetSpot.
- **v3.1 — Distribution, Notarization & 7x24 Weekly Insights**: Apple Developer ID signing + notarization/stapling in CI, `chenchaoyi/homebrew-tap` Cask automation, `ccy.dev` / `ccy.pub` short installer endpoints, and 7-day network stability, fault attribution & newcomer dwell reporting across CLI/TUI/Daemon/Menu Bar/Mobile.
