# OpenSpec — diting

Capability index. Each entry links to the canonical spec under `openspec/specs/`.
OpenSpec config lives in [`config.yaml`](config.yaml); agent workflow rules live
in [`../AGENTS.md`](../AGENTS.md) and [`AGENTS.md`](AGENTS.md).

Validate specs and active changes with the pinned OpenSpec 2.2.0 runner:

```bash
python3 scripts/openspec_check.py --specs
python3 scripts/openspec_check.py --changes
```

## Capabilities (canonical — 32 specs)

| Capability | Spec | What it owns |
|---|---|---|
| `analyze` | [specs/analyze/spec.md](specs/analyze/spec.md) | Pure-rules log post-processor, heuristics, anonymization, and LLM export |
| `anomaly-watchdog` | [specs/anomaly-watchdog/spec.md](specs/anomaly-watchdog/spec.md) | macOS Notification Centre alerting and per-event silence throttling |
| `ble-decoders` | [specs/ble-decoders/spec.md](specs/ble-decoders/spec.md) | Per-protocol BLE decoder framework (iBeacon, Eddystone, Apple Continuity, MS CDP, Ruuvi, Xiaomi, generic) |
| `ble-detail-modal` | [specs/ble-detail-modal/spec.md](specs/ble-detail-modal/spec.md) | Per-device BLE inspect modal: selection, RSSI sparkline, decoded payloads |
| `bluetooth-scanning` | [specs/bluetooth-scanning/spec.md](specs/bluetooth-scanning/spec.md) | BLE advertisement passthrough, schema-4 raw fields, vendor resolution, clustering, presence gate |
| `bonjour-detail-modal` | [specs/bonjour-detail-modal/spec.md](specs/bonjour-detail-modal/spec.md) | Per-service Bonjour inspect modal, TXT decode, co-hosted services, cross-surface hints |
| `capture-sessions` | [specs/capture-sessions/spec.md](specs/capture-sessions/spec.md) | Detached background capture session lifecycle (`diting capture start/list/status/stop/tail`) |
| `cli` | [specs/cli/spec.md](specs/cli/spec.md) | Subcommand vocabulary, `--json` contract, `--lang` precedence, exit codes |
| `companion-bridge` | [specs/companion-bridge/spec.md](specs/companion-bridge/spec.md) | Desktop companion runtime: pairing, push policy, encrypted relay flush, inbound command loop |
| `companion-protocol` | [specs/companion-protocol/spec.md](specs/companion-protocol/spec.md) | Canonical cross-repo wire contract (v3: events + command/media), schemas, fixtures, manifest |
| `environment-monitor` | [specs/environment-monitor/spec.md](specs/environment-monitor/spec.md) | RF-stir detector: per-AP σ baseline, fusion modes, cooldown/rearm, calibration |
| `event-log` | [specs/event-log/spec.md](specs/event-log/spec.md) | JSONL writer for `--log` and `diting stream`, flush semantics, locale-stable keys |
| `events` | [specs/events/spec.md](specs/events/spec.md) | Canonical event vocabulary, in-memory `EventRing`, event contracts |
| `familiarity-store` | [specs/familiarity-store/spec.md](specs/familiarity-store/spec.md) | Cross-session per-device familiarity baseline (`new` / `recurring` / `habitual`) |
| `headless-capture` | [specs/headless-capture/spec.md](specs/headless-capture/spec.md) | Non-interactive capture engine powering `diting stream` and managed capture sessions |
| `i18n` | [specs/i18n/spec.md](specs/i18n/spec.md) | Language resolution, `t()` lookup, CJK `pad_cells`/`fit_cells`, English-key JSONL invariant |
| `insights` | [specs/insights/spec.md](specs/insights/spec.md) | Real-time correlation engine producing severity-tagged insight events |
| `installation` | [specs/installation/spec.md](specs/installation/spec.md) | Release tarball layout, curl-bash installer, SHA-256 verification, `diting update` |
| `inventory` | [specs/inventory/spec.md](specs/inventory/spec.md) | `aps.yaml` loading, AP-name resolution, cluster labels, OUI vendor lookup |
| `lan-inventory` | [specs/lan-inventory/spec.md](specs/lan-inventory/spec.md) | Local subnet discovery (ARP + ICMP + NBNS + SSDP/UPnP + rDNS + Bonjour) and device classification |
| `link-health` | [specs/link-health/spec.md](specs/link-health/spec.md) | Gateway / WAN latency probes, jitter, loss bursts, latency spikes |
| `macos-helper` | [specs/macos-helper/spec.md](specs/macos-helper/spec.md) | Swift helper bundle (`diting-tianer.app`): TCC permissions, Wi-Fi/BLE/camera subcommands, schemas |
| `mdns-scanning` | [specs/mdns-scanning/spec.md](specs/mdns-scanning/spec.md) | Passive/active mDNS/Bonjour discovery, TXT decoders, vendor attribution |
| `permission-setup` | [specs/permission-setup/spec.md](specs/permission-setup/spec.md) | Install-time and `diting setup` TCC permission orchestration |
| `remote-camera` | [specs/remote-camera/spec.md](specs/remote-camera/spec.md) | Opt-in operator-initiated remote camera snapshot/stream session contract |
| `roam-detection` | [specs/roam-detection/spec.md](specs/roam-detection/spec.md) | 0–100 link scoring, +10 dB candidate threshold, press-`c` Wi-Fi radio cycle |
| `salience` | [specs/salience/spec.md](specs/salience/spec.md) | Event salience scoring (`noise`/`low`/`medium`/`high`) for UI emphasis and push gating |
| `scenes` | [specs/scenes/spec.md](specs/scenes/spec.md) | Environment profiles (`home`/`office`/`public`/`audit`), auto-detection, and `scenes.yaml` pinning |
| `threats` | [specs/threats/spec.md](specs/threats/spec.md) | Real-time wireless threat detection (evil twin, security downgrade, follower patterns) |
| `tui-shell` | [specs/tui-shell/spec.md](specs/tui-shell/spec.md) | Four-panel layout, view toggling, modals, zoom, GroupedFooter |
| `wifi-detail-modal` | [specs/wifi-detail-modal/spec.md](specs/wifi-detail-modal/spec.md) | Per-BSSID Wi-Fi inspect modal, signal history, roam history, and join confirmation |
| `wifi-scanning` | [specs/wifi-scanning/spec.md](specs/wifi-scanning/spec.md) | CoreWLAN scan via helper, beacon IE keys, redaction handling |

## Active changes

Changes are archived **in the same PR** once implemented (`openspec archive <id> --yes`).

| Change | Status |
|---|---|
| [remote-live-av](changes/remote-live-av/research.md) | Deferred (WebRTC + coturn shelved; future live transport pivoted to pure-443 HTTPS/WSS blind relay) |

## Archive

Historical archived changes (109+) live under `openspec/changes/archive/<YYYY-MM-DD>-<change-id>/`.

## Pre-OpenSpec history

The `docs/specs/v0.x.0-*.md` files predate this workflow and are preserved for
historical reference only. Canonical `openspec/specs/<name>/spec.md` files take
precedence on any discrepancy.
