<p align="right">
  <strong>English</strong> · <a href="docs/zh/README.md">中文</a>
</p>

<p align="center">
  <img src="docs/logo.svg" alt="diting" width="320">
</p>

<p align="center">
  <strong>Your Mac hears more than it tells you.</strong>
  <br>
  <sub>A macOS listening post for Wi-Fi, BLE, Bonjour, LAN inventory, link health, RF changes, room privacy checks, and encrypted mobile sync.</sub>
</p>

<p align="center">
  <a href="https://github.com/chenchaoyi/diting/actions/workflows/test.yml"><img src="https://github.com/chenchaoyi/diting/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/chenchaoyi/diting/releases"><img src="https://img.shields.io/github/v/release/chenchaoyi/diting?display_name=tag&cacheSeconds=300" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/chenchaoyi/diting?cacheSeconds=300" alt="license"></a>
</p>

---

<p align="center">
  <img src="docs/preview.svg" alt="diting TUI – Wi-Fi view" width="100%">
  <br>
  <sub><i>Wi-Fi view (default) — visible BSSIDs grouped by physical AP, live gateway + WAN link probe, channel diagnostics, and roam history.</i></sub>
</p>

<p align="center">
  <img src="docs/preview-ble.svg" alt="diting TUI – BLE view" width="100%">
  <br>
  <sub><i>BLE view (press <code>n</code> to cycle Wi-Fi / BLE / Bonjour / LAN) — Connected peripherals on top, Advertising devices below, labelled by decoded public protocol.</i></sub>
</p>

<p align="center">
  <img src="docs/preview-events.svg" alt="diting TUI – Events modal" width="100%">
  <br>
  <sub><i>Events modal (press <code>m</code> to open) — last 1000 roam / RF-stir / latency / loss / link / device events, per-AP σ baseline, and last-hour σ sparkline.</i></sub>
</p>

## At a glance

`diting` turns one Mac into an instrument-grade wireless and local-network listening post across six coordinated surfaces:

| Surface | Entry | What it owns |
|---|---|---|
| **TUI** | `diting` | High-density four-panel terminal instrument: Wi-Fi BSSID grouping, BLE decoders, Bonjour TXT inspection, LAN host actions, live σ sparklines, and 7-day weekly digest (`w`). |
| **Menu Bar** | `diting.app` | Calm monochrome-first SwiftUI `.accessory` popover: plain-language live Wi-Fi & internet verdict, quiet metrics strip, inline notification controls (`Important` / `Security` / `All` / `Off` + pause), 7-day stability summary, zero-terminal QR phone pairing, inline Device Review / History / Checkup drawers, and TUI launcher. |
| **Daemon** | `diting daemon` | User-level `launchd` 24x7 sentinel (`dev.ccy.diting.daemon`): unattended LAN arrival tracking, Wi-Fi / gateway / WAN outage logging, 7-day stability & newcomer reporting, and encrypted mobile command execution. |
| **Agent & Script CLI** | `diting <cmd> --json` | Self-describing (`diting capabilities --json`), JSON-first command surface with canonical JSONL streaming, stable English keys, zero tracebacks, and deterministic exit codes (`0` / `1` / `2`). |
| **Blind Relay** | `relay/` (`diting-relay.ccy.dev`) | Zero-knowledge Cloudflare Worker + Durable Object WebSocket + D1 relay: forwards libsodium `secretbox` ciphertext only and rings content-free `opaque` APNs doorbells. |
| **Mobile Companion** | `diting-mobile` | Dual-environment iOS / Android app: **Local** mode (phone Wi-Fi / LAN / Bonjour / BLE proximity radar / anti-stalking / speed & bufferbloat) + **Remote** mode (paired Mac overview, cross-network home LAN inventory, remote checkup / WoL / port probe, opt-in remote camera) + unified cross-environment notification inbox. |

## Quick start

### Install via curl (one line)

```bash
curl -fsSL https://ccy.dev/diting/install | bash
diting
```

From mainland China, use the domestic edge endpoint so fetching the installer never blocks on `raw.githubusercontent.com`:

```bash
curl -fsSL https://ccy.pub/diting/install | bash
```

### Install via Homebrew

```bash
brew install --cask chenchaoyi/tap/diting
diting setup
diting
```

`chenchaoyi/tap/diting` installs both the `diting` CLI binary and `/Applications/diting.app` in lockstep.

### Signing, notarization & macOS permissions

- **Zero toolchain prerequisites.** Release builds ship a self-contained binary plus the universal2 `diting.app` Menu Bar & TCC bundle (`~/.local/share/diting/` and `~/Library/Application Support/diting/` for `curl` installs; `/Applications/diting.app` for Homebrew Cask). No Python, `uv`, or Xcode Command Line Tools required.
- **Apple Developer ID signed & notarized.** Both `diting` and `diting.app` are signed under Hardened Runtime with a stable Apple Developer ID identity and notarized + stapled by Apple. Gatekeeper verifies them cleanly, and macOS TCC grants (**Location Services → Bluetooth → Notifications**, plus optional **Camera**) stay anchored across upgrades without re-prompting.
- **Guided first-run onboarding.** On first run (or anytime via `diting setup`), `diting.app` walks through Location, Bluetooth, and Notifications one prompt at a time.

> **Why a `.app` bundle?** macOS 14.4+ redacts Wi-Fi SSID and BSSID to `None` unless the calling process belongs to an `.app` bundle granted Location Services, and CoreBluetooth requires `NSBluetoothAlwaysUsageDescription`. Plain CLI binaries cannot hold either grant; `diting.app` owns those permissions once for the CLI, TUI, Daemon, and Menu Bar alike.

### Updating & pinning versions

```bash
diting update --check     # check whether a newer release is out
diting update             # upgrade in place (delegates to `brew upgrade --cask diting` on Homebrew installs)
```

Pin a specific release or select a GitHub release-asset mirror explicitly:

```bash
DITING_VERSION=v3.4.0 curl -fsSL https://ccy.dev/diting/install | bash
DITING_INSTALL_MIRROR=ghproxy curl -fsSL https://ccy.pub/diting/install | bash
```

When GitHub release downloads stall (`curl --max-time 20`), `install.sh` automatically walks public mirrors (`ghfast.top` → `gh-proxy.com` → `ghproxy.net`), rejects HTML error pages posing as HTTP `200`, and verifies every tarball against `SHASUMS256.txt`. Other `DITING_INSTALL_MIRROR` values:

- `github` — canonical GitHub URLs only, no mirror fallback.
- `https://your-proxy.example/` — custom prefix proxy (`<proxy><github-url>`).

If you fetch `install.sh` directly from `raw.githubusercontent.com` on a network where that host resets TLS (`SSL_ERROR_SYSCALL`) and cannot reach `ccy.pub`, you can prefix the raw URL (`curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/chenchaoyi/diting/main/install.sh -o install.sh`), inspect `install.sh` locally (`less install.sh`), and run `bash install.sh` — piping any third-party proxy directly to `bash` trusts that proxy with the script body, whereas `SHASUMS256.txt` only protects the release tarballs.

### From source (for contributors)

Requires macOS 13+, Python 3.11+, [uv](https://docs.astral.sh/uv/), and Xcode Command Line Tools (for building `helper/diting.app` from Swift sources).

```bash
git clone https://github.com/chenchaoyi/diting.git
cd diting
uv sync --all-groups
make helper               # build + sign helper/diting.app
open helper/diting.app    # grant Location → Bluetooth → Notifications once
uv run diting
```

`uv run diting` and an installed `diting` coexist cleanly on the same Mac: developer runs prefer the in-repo `helper/diting.app` first.

## Why

macOS perceives a dense field of signal around your Mac — Wi-Fi networks appearing and fading, BLE devices broadcasting nearby, local hosts answering ARP and Bonjour, gateway latency stretching, RF noise rising — and its built-in UI surfaces almost none of it. Apple's Wi-Fi menu reports the *current* signal and nothing else. Bluetooth Settings lists paired accessories, never what is broadcasting in the room. macOS offers no built-in surface for "is my gateway dropping packets while RSSI looks fine" or "which physical AP am I stuck on."

`diting` exposes that layer directly on top of CoreWLAN, CoreBluetooth, SCDynamicStore, and local socket probes:

- **Wi-Fi visibility.** Every BSSID in range, grouped by physical AP. Plain-language diagnostics on top of dense scan data — visible-BSSID counts, channel utilization (`BSS Load` IE), 802.11r/k/v capability flags, channel crowding, least-crowded channel hints, and a 0–100 roam score with explicit reasons. Roams log as they happen, tagged `[band switch on <AP>]` vs `[inter-AP roam]`.
- **BLE deep identification.** Two live sections: *Connected* peripherals currently associated with your Mac (AirPods, Magic Keyboard, Apple Watch — devices that stop advertising while connected and vanish from ordinary BLE scanners), and *Advertising* devices nearby — decoded from public advertisement frames into `AirTag`, `Find My`, `iBeacon`, `Eddystone-URL`, `Tile`, `SmartTag`, `Google FMDN`, `Xiaomi MiBeacon`, `RuuviTag`, `Swift Pair`, `iPhone`, `iPad`, `Mac`, `Apple Watch`, `HomePod`, and `Apple TV` instead of an undifferentiated vendor wall. Press `i` or `Enter` on any row (Wi-Fi, BLE, Bonjour, or LAN) to open its detail modal with raw fields, decoded payloads, RSSI history sparklines, and interactive diagnostics.
- **Link health.** Continuous 1 Hz gateway + WAN probes. The `Link` row reads `gw 4 ms · 0% · WAN 14 ms · 0% · jitter 2 ms`, separating Wi-Fi airtime degradation from upstream router or ISP packet loss even when your AP reads `-52 dBm`.
- **RF environment monitor.** Rolling per-AP RSSI standard deviation (`σ`) with a `stable` / `active` qualifier (or `quiet` after `diting calibrate`). Surfaces "something changed in the RF multipath field" as correlation, never causation. **NOT** Wi-Fi sensing — see [`docs/explainers/wifi-sensing.md`](docs/explainers/wifi-sensing.md) for what Tier 0 RSSI variance can and cannot claim.
- **Unified event stream.** Roams, RF stirs, latency spikes, loss bursts, link transitions, wireless threats, and BLE / LAN / Bonjour arrivals flow into one ring buffer. Browse the last 1000 events in the TUI (`m`), stream headless JSONL (`diting stream`), or run detached named sessions (`diting capture`).

For instance: you walk from the study to the living room and your Mac stays glued to the AP it joined five hours ago at `-75 dBm`, ignoring a `-45 dBm` radio on the same SSID three metres away. Video calls stutter. Apple's menu shows full bars or vague slowness; `diting` names the exact BSSID and physical AP, scores the better candidate, and binds `c` to cycle Wi-Fi power so macOS re-runs auto-join onto the strongest radio in one keystroke.

## Menu bar & 24x7 sentinel (`diting.app` & `diting daemon`)

You do not need an open terminal window to keep watching your network:

- **`diting daemon` (`launchd` background service).** `diting daemon install` registers and starts `~/Library/LaunchAgents/dev.ccy.diting.daemon.plist` under your user account (no `sudo`, no root daemon). It continuously monitors Wi-Fi link state, gateway/WAN outages, LAN host arrivals/departures, unfamiliar device dwell times, and encrypted `diting-mobile` sync, writing atomic status snapshots to `~/.diting/daemon-status.json` (`0600`).
- **`diting.app` Menu Bar popover.** Running `open -a diting` (or toggling **Launch at login: On** inside the popover's settings drawer) places a calm, monochrome-first native SwiftUI instrument (`408 pt`) in the macOS Menu Bar:
  - Instant (`< 50 ms`) live Wi-Fi SSID / AP and plain-language health verdict directly from in-process CoreWLAN + `SCDynamicStore`, paired with a single quiet metrics strip (`Signal · Router · Internet · N devices`) where only degraded metrics take semantic color.
  - Inline **Notifications & Startup** settings drawer (`bell` icon) — one-click alert level (`Important` default, `Security`, `All`, `Off`), temporary pause (`1h` / `8h`), `Mac banners` and `Phone push` switches, plain-language zero-raw-IP alert banners that deep-link directly into the matching drawer on click, and non-destructive **Launch at login** toggle (`--keep-running`).
  - Calm **Past 7 days** stability summary with monochrome daily bars, plain-language outage attribution drill-down (filtering out laptop away-from-Wi-Fi commute intervals), and one-click **Copy report** Markdown export.
  - Inline **Device Review** drawer — review online and 7-day devices, confirm recognized household devices (or baseline all online LAN hosts in two clicks), and flag unknown peers without nagging on shared `office`/`public` networks.
  - Inline **Activity & Outage Log** drawer — browse 24h / 7d outages, network transitions, device arrivals, and security alerts with inline next-step guidance, category chips, search, and Markdown export.
  - Inline **Security Checkup** drawer — fuses warm 24x7 daemon LAN + BLE inventory with active probes to audit unknown LAN cameras (distinguishing confirmed household cameras), Wi-Fi spy-APs, separated BLE trackers, and router exposures (Telnet/management ports, UPnP port-forwarding rules, NAT-PMP, DNS hijack) with plain-language remediation and RFC 1918 router admin launch.
  - Inline **Mobile Companion QR pairing** with E2E-encrypted peer identity display (`<Phone Name / Model> · v<app> · <age>` vs `Awaiting phone scan`), relay reachability check, and **Remote Camera** privacy toggle — no terminal required.
  - One-click daemon start/stop/restart and a self-cleaning Terminal launcher for the full engineer **TUI**.
- **Seamless TUI coexistence.** Launching `diting` in a terminal while the daemon is running automatically detects `~/.diting/daemon.lock`, displays `daemon: active` in the header, and mutes duplicate companion egress and outage writes from the TUI process.
- **Outage ledger & 7-day weekly report (`diting outages` & `diting report` / TUI `w`).** Every Wi-Fi drop, gateway failure, or upstream ISP blackout is recorded to `~/.diting/diting-outages.jsonl` with root-cause attribution (`wifi`, `router`, `wan`). Press `w` in the TUI or run `diting report --days 7 --markdown` to get a 7-day health score, ISP vs router vs Wi-Fi blame breakdown, 24-hour peak slowdown window detection, and unfamiliar LAN/BLE newcomer dwell summaries.

## Room privacy & router checkup (`diting checkup`)

When checking into a hotel, sublet, meeting room, or auditing your own home network, `diting checkup` runs an explicit, bounded four-plane security sweep (`diting checkup` for a human report, `diting checkup --json` for structured machine evidence):

1. **LAN hidden-camera & media endpoints.** Sweeps the local subnet, sends ONVIF WS-Discovery probes, checks bounded camera TCP ports (`80`, `443`, `554`, `8000`, `8080`, `8554`, `37777`, …), and verifies live RTSP `OPTIONS` responses and HTTP camera server banners so ordinary hosts are distinguished from streaming IP cameras and NVRs.
2. **Nearby Wi-Fi camera APs.** Flags standalone direct-connect spy-camera and battery-cam SSID / OUI patterns broadcasting in range even when they are not joined to your Wi-Fi.
3. **Unknown BLE trackers.** Isolates personal tracking tags (`AirTag`, separated `Find My` accessories, `SmartTag`, `Tile`, Google Find My Device network tags) and BLE camera provisioning beacons from harmless headphones and laptops.
4. **Read-only router & gateway security audit.** Queries UPnP IGD (`GetGenericPortMappingEntry`) and NAT-PMP on the default gateway to uncover silent port-forwarding holes, checks risky management ports exposed on the router (`21`, `23`, `7547` TR-069, `5555` ADB, `3389`, …), and compares randomized NXDOMAIN lookups against trusted public resolvers to catch router DNS hijacking.

**Honest physical boundary:** `diting checkup` audits wireless and IP control planes. A purely offline camera recording locally to an SD card with all radios disabled emits zero packets — combine `diting checkup` with a visual lens and IR check in high-risk rooms.

## Mobile companion (`diting-mobile` & `diting companion`)

Pair `diting` with **diting-mobile** so your phone works both as a remote window into your Mac's network and as a portable scanner for whatever network is in your pocket:

- **Dual-environment workspace (`Local | Remote`).** Flip the top environment switcher in `diting-mobile` to re-layout the entire app with zero greyed-out tabs:
  - **Local (phone sensors):** BLE proximity radar ("warmer / colder" walk-down finder) + `follows_you` anti-stalking detector, local LAN host sweep (automatically fused with your Mac's full ARP table when on the same Wi-Fi), Bonjour service inspector, and Link diagnostics (radio state, gateway/WAN probes, speed & bufferbloat test, Wi-Fi room sweet-spot mapper).
  - **Remote (paired Mac, from anywhere):** Live Mac link & daemon overview, 7-day weekly stability & newcomer insights card, persistent cross-network home LAN inventory (inspect home devices from the office or on 5G), remote control commands (trigger `checkup.run`, `lan.refresh`, Wake-on-LAN `lan.wol`, active-subnet `lan.port_scan`, device alias & trust tagging), and opt-in live remote camera check-in.
  - **Unified Notification Center.** One chronological inbox combining `[Local]` and `[Remote]` alerts without forcing mode switches, equipped with origin (`All / Local / Remote`), `Alerts only`, category, time-window, and full-text filters.
- **End-to-end encrypted by default.** Pair from the `diting.app` Menu Bar popover, press `k` in the TUI, or run `diting companion pair`. The 256-bit symmetric key travels **only inside the QR code** (`diting-pair://v1?...`); every event, snapshot, command, and camera frame is sealed with libsodium XSalsa20-Poly1305 (`secretbox`).
- **Zero-knowledge blind relay (`https://diting-relay.ccy.dev`).** The Cloudflare Worker + Durable Object WebSocket + D1 relay authenticates channels via `sha256(HMAC(key, "diting-companion/v1 relay-auth"))`, forwards ciphertext envelopes only, enforces `410 Gone` tombstones on unpaired channels, and defaults to content-free `opaque` APNs pushes decrypted locally on your iPhone inside the Notification Service Extension (no SSID, BSSID, IP, MAC, or hostname ever touches Apple or Cloudflare in plaintext).
- **Honest limit.** Remote visibility comes from your paired Mac. Run `diting daemon install` on an awake desktop Mac (Mac mini, iMac, or docked MacBook) for 24x7 home coverage; when a laptop closes its lid and sleeps, remote telemetry pauses until wake.

## Scenes (`--scene SCENE`)

`diting` adapts thresholds and active-probe politeness to *where you are right now*:

| Scene | Typical environment | BLE presence gate | Active LAN probing |
|---|---|---|---|
| `home` (default) | Apartment / home Wi-Fi | **5 s** — suppresses single-packet ghost flicker while keeping brief walk-bys | **on** |
| `office` | Corporate floor, 802.1X / dense multi-AP Wi-Fi | **15 s** — absorbs Apple Continuity RPA rotation churn | **on** |
| `public` | Cafe / hotel / airport / train Wi-Fi | **30 s** — filters transient passers-by | **off** (one-shot `P` consent modal) |
| `audit` | Explicit troubleshooting, lab debug, security sweep | **0 s** — records every single advertisement | **on** |

### Auto-detection & `scenes.yaml` pinning

When neither `--scene` nor `DITING_SCENE` is passed, `diting` inspects local Wi-Fi state at startup (zero network traffic):

1. Match in `~/.config/diting/scenes.yaml` (by `ssid` or `gateway_mac` for shared SSIDs like `eduroam`) → pinned scene.
2. WPA2 / WPA3 Enterprise (802.1X) authentication or `≥ 30` visible BSSIDs → `office`.
3. Otherwise → `home` (`public` remains explicit because captive portals cannot be distinguished passively).

```yaml
# ~/.config/diting/scenes.yaml (copy from scenes.example.yaml)
networks:
  - ssid: HomeNet
    scene: home
  - ssid: CorpWiFi
    scene: office
  - gateway_mac: 14:51:7e:71:5a:1a
    scene: office
```

Silence the startup scene banner on stderr with `DITING_SCENE_QUIET=1`, or override the BLE gate for a single run with `--ble-presence-gate 0s`.

## LAN identification

Cycle to the fourth Nearby view (`n`) to inventory your local `/24` subnet (or `/22` — 1022 hosts — with `DITING_LAN_INVENTORY_WIDE=1`) without logging into your router:

- **Three-tier IEEE OUI resolution** — MA-L (24-bit) → MA-M (28-bit) → MA-S (36-bit), longest prefix wins across ~57,000 bundled vendor mappings so sub-allocated smart-home modules (Tuya, Aqara, Tapo, Imou, Espressif) resolve cleanly alongside normalized display names (`NEW H3C TECHNOLOGIES CO., LTD` → `New H3C`).
- **Reverse DNS + live Bonjour fusion** — merges PTR hostnames with active mDNS service records (`_airplay._tcp`, `_hap._tcp`, `_smb._tcp`, `_ipp._tcp`, …) sharing the host's IP.
- **Scene-gated active discovery** — unicast NBNS Status Query (`UDP 137`), multicast SSDP `M-SEARCH` (`UDP 1900`), meta-service mDNS browse (`UDP 5353`), and hardened UPnP `LOCATION` XML `friendlyName` / `modelName` extraction (RFC 1918 sender-IP pinned, no redirects, XXE-blocked).
- **TTL & 12-class classifier** — combines ICMP TTL OS buckets (`unix` 50–64, `windows` 100–128, `router` 200–255), vendor, Bonjour services, and NBNS/UPnP metadata into `phone | tablet | laptop | desktop | tv | camera | smart-home | printer | nas | gaming | speaker | router`.
- **Interactive host actions (`Enter` / `i` on any LAN row)** — run live ICMP ping check (`p`), bounded TCP service port probe (`s`), magic-packet Wake-on-LAN (`w`), or toggle `verified` / `unverified` trust status (`t`). Hosts first seen within 24 hours carry a `[new]` badge.

In `public` scene, active probing stays off by default; pressing uppercase **`P`** on the LAN panel opens a 2-second cooldown consent dialog for a single active sweep (logged as `lan_active_probe_consented`) before reverting immediately to passive mode.

## After-the-fact analysis (`diting analyze`)

Record any TUI session with `diting --log` or capture headlessly with `diting stream --sensors all --out cap.jsonl` (or `diting capture start --name nightwatch --sensors all`), then run `diting analyze`:

```bash
diting analyze diting-*.jsonl --since 30d
```

Alongside per-session fault heuristics (`Frequent inter-AP roams`, `Real packet loss observed`, `Repeated disassociations`, actionable TODOs), multi-hour (`≥ 2 h`) and multi-file runs compute **temporal & population intelligence**:

- **BLE arrival rhythm & dwell distribution** — peak/quiet hours and transient pass-bys vs lingering vs resident devices (`p50` / `p90`), counted strictly by **stable physical identity** across BLE MAC/UUID rotation (see [`docs/explainers/ble-identity.md`](docs/explainers/ble-identity.md)).
- **Scene-aware off-hours activity & cross-signal coincidences** — highlights overnight office anomalies or airtime-contention hypotheses where packet loss clusters inside peak arrival windows.
- **ASCII density visuals & silence semantics** — 24-hour distribution bars, 7x24 `▁▂▃▄▅▆▇█` day×hour heatmaps, rolling 7-day trends, top BSSID / BLE / DHCP contributors, and explicit monitoring-coverage proof ("probed, 0 spikes" vs "sensor not enabled").

### One-step AI briefing (`--for-llm --anonymize`)

```bash
diting analyze diting-*.jsonl --since 30d --for-llm --anonymize
```

Writes one self-contained `./diting-analysis-for-llm-<timestamp>.md` (domain analyst prompt + glossary + full Markdown report) and **copies it straight to your macOS clipboard** — open Claude, ChatGPT, DeepSeek, Gemini, or Kimi and press `⌘V`.

- Add `--anonymize` before pasting into a public LLM: SSIDs, BSSIDs, RFC 1918 IPs, hostnames, BLE names/IDs, and LAN MACs become deterministic handles (`SSID_1`, `AP_1`, `IP_1`, `HOST_1`, `BLE_1`, `MAC_1`). The handle↔original legend prints **only to your terminal**, never to the file or clipboard.
- Add `--raw` when you also want to attach the full `.jsonl` event log (or a scrubbed `diting-raw-anonymized-<timestamp>.jsonl` under `--anonymize`) for timestamp-level deep dives.

## Use from an agent or a script

Every read and control verb is JSON-first and self-describing. Discover the live schema with `diting capabilities --json`:

```bash
diting capabilities --json | jq '.commands[].name'           # discover all 19 canonical verbs
diting status --json | jq .connection.rssi_dbm               # current RSSI (exits 1 if disassociated)
diting scan --wifi --ble --lan --mdns --json                 # multi-sensor one-shot snapshot
diting checkup --json | jq '{verdict, gateway_audit}'        # room privacy + router security verdict
diting troubleshoot zoom --json | jq .recommendations        # scenario-guided link diagnosis
diting outages --days 7 --json | jq .uptime_pct              # 7-day uptime & outage ledger
diting history --since 24h --category outages --json         # unified historical activity & outage timeline
diting devices --unconfirmed --json                          # online + 7-day device review & trust actions
diting notify --json                                         # alert mode, snooze, cooldown & channel prefs
diting report --days 7 --json | jq '{score, grade, devices}' # 7-day stability & newcomer digest
diting daemon status --json                                  # 24x7 launchd sentinel state
diting stream --sensors all --duration 5m | jq -c 'select(.type=="roam")'
```

- **`--json`-capable commands (`json-object` / `json-lines`):** `status` / `scan` / `analyze` / `replay` / `troubleshoot` / `checkup` / `outages` / `history` / `devices` / `notify` / `report` / `companion` / `daemon` / `capture` / `setup` / `update` / `capabilities` accept `--json`; `stream` and `replay --json` emit canonical newline-delimited JSONL.
- **Hard contracts:** under `--json`, `stdout` carries pure JSON only; banners, scene notices, and structured errors (`{"error": "...", "code": N}`) go to `stderr`. JSON keys remain stable English even under `--lang zh`. Python tracebacks are never printed unless `DITING_DEBUG=1` is set. Exit codes: `0` ok · `1` runtime / sensor / unassociated state · `2` usage error.
- Full patterns and schema notes live in [`docs/agents.md`](docs/agents.md).

## Bindings

| Key | Action |
|-----|--------|
| `q` | quit TUI |
| `p` | pause / resume polling |
| `r` | force an immediate rescan (CoreWLAN ~5 s radio throttle still applies) |
| `s` | cycle sort order — Wi-Fi: by AP ↔ by signal; Bonjour: by service ↔ by host |
| `n` | cycle Nearby panel: Wi-Fi BSSIDs → BLE → Bonjour → LAN |
| `z` / `Esc` | zoom / restore the Nearby panel to full screen (follows `n` across views) |
| `↑` / `↓` | move row selection in the active Nearby list |
| `Enter` / `i` | open detail modal for the selected Wi-Fi, BLE, Bonjour, or LAN row |
| `c` | Wi-Fi view: force re-roam (cycles Wi-Fi power so macOS re-associates to the strongest BSSID) |
| `j` | Wi-Fi detail modal: join the inspected SSID (Touch ID / Keychain for saved networks; native password prompt for new personal SSIDs) |
| `p` / `s` / `w` / `t` | LAN detail modal: ICMP ping (`p`) · TCP port probe (`s`) · Wake-on-LAN (`w`) · toggle verified trust (`t`) |
| `P` | LAN view (`public` scene only): open 2-second cooldown consent modal for one active LAN probe sweep |
| `m` | open / close Events browser (`0`–`8` filter by category; `Enter` / `→` expand launch census) |
| `w` | open / close the 7-day Network & Device Weekly Report modal |
| `k` | open / close Mobile Companion modal (`r` re-pair · `u` unpair · `c` toggle remote camera) |
| `b` | open / close Wi-Fi, link, RF, and BLE glossary (`Basics`) |
| `?` | open / close in-app Help |

## CLI reference

All 19 non-TUI subcommands — `status`, `scan`, `stream`, `calibrate`, `analyze`, `replay`, `troubleshoot`, `checkup`, `outages`, `history`, `devices`, `notify`, `report`, `companion`, `daemon`, `capture`, `setup`, `update`, `capabilities` — run headlessly without launching the dashboard:

```bash
diting --lang zh                              # launch TUI in Chinese (autodetects zh_CN locale by default)
diting status [--json]                        # current Wi-Fi association + permission snapshot
diting scan [--wifi] [--ble] [--lan] [--mdns] [--duration 4s] [--json]
diting stream [--sensors wifi,latency,rf|all] [--duration 5m] [--out cap.jsonl] [--notify]
diting capture start --name watch --sensors all   # detached background capture (list / status / tail / stop)
diting analyze [cap.jsonl ...] [--since 7d] [--for-llm] [--anonymize] [--raw] [--json]
diting replay cap.jsonl [--type roam,loss_burst] [--no-delay] [--json]
diting troubleshoot <zoom|slow|roam> [--log cap.jsonl] [--json]
diting checkup [--no-ports] [--no-wifi] [--no-ble] [--no-gateway] [--json]
diting outages [--days 7] [--raw] [--json]    # recorded Wi-Fi / gateway / WAN outage history & uptime %
diting history [--since 7d] [--category all|outages|network|devices|security] [--search Q] [--markdown] [--json]
diting devices [list|trust|flag|reset|trust-active] [ID] [--unconfirmed] [--active] [--alias NAME] [--json]
diting notify [status|mode|snooze|resume|desktop|mobile|cooldown|category|quiet-hours] [--json]
diting report [--days 7] [--markdown] [--json]    # 7-day stability score, fault attribution & newcomer dwell
diting daemon <install|uninstall|start|stop|restart|status|logs> [--json]
diting companion <pair|status|unpair|camera> [--relay URL] [--json]
diting calibrate [--duration 300]             # record empty-room RSSI baseline to ./diting-baseline.json
diting setup [--json]                         # drive or verify macOS Location / Bluetooth / Notification grants
diting update [--check] [--json]              # check for or install the latest release
diting capabilities [--json]                  # self-describing machine manifest of the CLI
```

Deprecated v1 verbs (`once` → `status`, `watch` / `monitor` → `stream`) remain functional aliases with a one-line stderr notice.

## Configuration

### AP aliases (`aps.yaml`, optional)

Without configuration, `diting` auto-clusters radios sharing a physical AP under labels like `?40:fe:95`. To display spatial names (`2F-living (5G)` and `[band switch on 2F-living: 5G → 2.4G]`), place `aps.yaml` in `~/.config/diting/aps.yaml` (see [`aps.example.yaml`](aps.example.yaml)):

```yaml
aps:
  - name: 1F-study
    mgmt_mac: 40:fe:95:8a:3c:07
  - name: 2F-living
    mgmt_mac: 40:fe:95:8a:3c:54
```

Copy each AP's management MAC from your controller's AP list (Ubiquiti, Aruba, H3C, Cisco, ASUS mesh); `diting` matches per-radio BSSIDs within the chip's `+8` last-octet window automatically, with `radio_overrides` available for randomized-MAC SKUs.

### Environment variables

| Variable | Default | Effect |
|---|---|---|
| `DITING_LANG` | autodetected | Interface language (`en` or `zh`), equivalent to `--lang`. |
| `DITING_CONFIG_DIR` | `~/.config/diting` (`$XDG_CONFIG_HOME/diting`) | Directory for `aps.yaml`, `scenes.yaml`, `notifications.json`, `diting-familiarity.json`, and `diting-companion.json` (falls back to existing `./<file>` in CWD). |
| `DITING_STATE_DIR` | `~/.diting` | Runtime directory for `daemon-status.json`, `daemon.lock`, `diting-outages.jsonl`, managed `capture` sessions, and rolling daemon logs. |
| `DITING_INVENTORY` | `~/.config/diting/aps.yaml` | Explicit path to `aps.yaml`. |
| `DITING_SCENES_FILE` | `~/.config/diting/scenes.yaml` | Explicit path to `scenes.yaml`; `DITING_SCENE` overrides the active scene directly. |
| `DITING_HELPER` | auto-discovered | Explicit path to `diting.app` (or legacy `diting-tianer.app`). Search order: `<repo>/helper/diting.app` → `/Applications/diting.app` → `~/Applications/diting.app` → `~/Library/Application Support/diting/diting.app`. |
| `DITING_SCAN_INTERVAL` | `7` | Seconds between Wi-Fi scans (floor `3`; CoreWLAN throttles scans below ~5 s). |
| `DITING_LATENCY_WAN_TARGET` | first non-gateway DNS from `scutil --dns` | Explicit WAN ping target IP (e.g. `1.1.1.1` on networks that permit external ICMP/probe). |
| `DITING_LAN_INVENTORY_WIDE` | unset | Set `1` to expand LAN discovery from `/24` (254 hosts) to `/22` (1022 hosts). |
| `DITING_LAN_PROBE` | scene default | `0` or `1` to force active LAN probing (NBNS / SSDP / mDNS-meta) off or on regardless of scene. |
| `DITING_LAN_UPNP_FETCH` | `1` | Set `0` to keep SSDP `M-SEARCH` enabled while skipping HTTP `LOCATION` XML fetches. |
| `DITING_COMPANION` | unset | Set `0` (or pass `--no-companion`) to mute companion forwarding for this run without unpairing. |
| `DITING_COMPANION_RELAY` | `https://diting-relay.ccy.dev` | Override the blind companion relay base URL used during `diting companion pair`. |
| `DITING_COMPANION_STATE` | `~/.config/diting/diting-companion.json` | Explicit path to the `0600` companion pairing secret file (and sibling `.seq` cursor). |
| `DITING_COMPANION_PUSH_PRIVACY` | `opaque` | APNs push doorbell privacy: `opaque` sends category-only content-free pushes decrypted locally on the phone; `summary` opts into one-line cleartext push text. |
| `DITING_INSTALL_MIRROR` | `auto` | Installer / `diting update` mirror policy: `auto`, `ghproxy`, `github`, or `https://custom-proxy/`. |
| `DITING_DEBUG` | unset | Set `1` to re-raise raw Python tracebacks on unexpected CLI errors. |

## macOS caveats

- **`(hidden)` vs `(redacted)` SSIDs.** `(hidden)` means the AP blanks its 802.11 SSID IE while still advertising BSSID, channel, RSSI, and security normally. `(redacted)` means `diting.app` lacks macOS Location Services permission — run `diting setup` to restore real SSIDs and BSSIDs.
- **`Tx Rate` and `Max Link Speed` can diverge.** `transmitRate` and `maximumLinkSpeed` come from distinct CoreWLAN APIs (frame aggregation vs negotiated PHY/MCS ceiling); `current ≤ max` is not an invariant.
- **Diagnostics are hints, not Apple's internal roaming engine.** Roam scores and channel suggestions derive from the BSSIDs visible to CoreWLAN in the latest sweep; treat them as where to look next.
- **BLE identifier rotation & range.** Modern phones, watches, and tags rotate BLE addresses roughly every 15 minutes, and CoreBluetooth exposes per-host UUIDs rather than raw BLE MACs. `diting` merges obvious live duplicates conservatively (`(merged N)`), derives rotation-resistant identities from public payload anchors rather than spoofable names ([`docs/explainers/ble-identity.md`](docs/explainers/ble-identity.md)), and never connects to proprietary GATT services just to guess phone sub-models.
- **Connected BLE peripherals show `—` for RSSI.** Calling `readRSSI()` mid-session perturbs active audio/HID links; `diting` lists connected peripherals cleanly without probing their live radio link.
- **Tier 0 RF monitor ≠ Wi-Fi sensing.** macOS does not expose 802.11 Channel State Information (CSI). The `Environment` strip tracks rolling RSSI variance (`stable` / `active` / `quiet`), never people-counting, pose, or breathing rate ([`docs/explainers/wifi-sensing.md`](docs/explainers/wifi-sensing.md)).

## The name

**diting (谛听)** is the mythical mount of Kṣitigarbha Bodhisattva (地藏王菩萨) in Chinese Buddhist lore. With one ear pressed to the ground, it hears across the ten directions to tell truth from illusion. Your Mac sits in a smaller ten directions of its own — Wi-Fi radios roaming, BLE beacons whispering, upstream packets dropping — and stays quiet about almost all of it until asked.

*(Early releases shipped the macOS sensor sidecar as a separate `diting-tianer.app` bundle named after **tianer / 天耳**, the clairaudient ear; in v3 that sensor ear and the macOS Menu Bar control center converged into the unified **`diting.app`** bundle.)*

## Documentation

| Document | Scope |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) ([中文](docs/zh/architecture.md)) | Six-surface product architecture (`CLI`, `TUI`, `Daemon`, `Menu Bar`, `Relay`, `Mobile`) and cross-repo protocol boundaries |
| [`docs/agents.md`](docs/agents.md) ([中文](docs/zh/agents.md)) | Agent & automation guide: `capabilities --json`, stdout/stderr contracts, exit codes, and `jq` recipes |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) ([中文](docs/zh/DEVELOPMENT.md)) | Local setup, `make check` gate, bilingual discipline, BSSID clustering internals, and `companion-protocol` sync |
| [`docs/workflow.md`](docs/workflow.md) ([中文](docs/zh/workflow.md)) | OpenSpec 2.x spec-driven workflow, branch rules, bug-to-guard class-wide sweeps, and same-PR archiving |
| [`docs/RELEASE.md`](docs/RELEASE.md) ([中文](docs/zh/RELEASE.md)) | Release pipeline, Developer ID signing & Apple notarization, Homebrew Tap automation, and Release Test Report schema |
| [`tests/TESTING.md`](tests/TESTING.md) ([中文](docs/zh/TESTING.md)) | Canonical test plan mapping OpenSpec requirements and regression guards to automated tests |
| [`helper/README.md`](helper/README.md) ([中文](docs/zh/HELPER.md)) | `diting.app` Menu Bar & TCC bundle internals, subcommand schemas, and 802.11 beacon IE fields |
| [`relay/README.md`](relay/README.md) | Blind Cloudflare Worker + Durable Object WebSocket + D1 + APNs relay deployment and security contract |
| [`SECURITY.md`](SECURITY.md) | Secret storage boundaries, rotation playbook, blind-relay guarantees, and active-probe SSRF/XXE guards |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Recurring engineering pitfalls and concrete diagnostic checks |
| [`docs/explainers/wifi-sensing.md`](docs/explainers/wifi-sensing.md) ([中文](docs/zh/explainers/wifi-sensing.md)) | Capability ladder from Tier 0 RSSI variance to CSI sensing — what `diting` deliberately does not claim |
| [`docs/explainers/ble-identity.md`](docs/explainers/ble-identity.md) ([中文](docs/zh/explainers/ble-identity.md)) | How `diting` derives stable BLE device identities across privacy MAC/UUID rotation |
| [`docs/explainers/lan-inventory-arp.md`](docs/explainers/lan-inventory-arp.md) ([中文](docs/zh/explainers/lan-inventory-arp.md)) | Layered ARP, OUI, Bonjour, NBNS, SSDP/UPnP, and TTL device classification design |

## Roadmap

Shipped milestones (four-view TUI, `diting.app` Menu Bar, `diting daemon` 24x7 sentinel, 7-day weekly insights, `diting checkup` camera/tracker/gateway audit, `diting troubleshoot`, `diting replay`, and dual-environment `diting-mobile` E2EE sync) live in [`CHANGELOG.md`](CHANGELOG.md). Active future directions:

- **Near-term**
  - **Pin-a-BSSID join.** Extend Wi-Fi detail `j` so you can associate to one specific BSSID inside a multi-AP ESS for A/B radio testing without walking between rooms.
  - **Conservative auto-roam mode.** Optional hands-free radio cycle when a same-SSID candidate stays `≥ +12 dB` stronger for a sustained dwell window without active voice/video traffic.
  - **In-TUI multi-hour trend strips.** Inline RSSI, gateway/WAN RTT, and channel-utilization timelines backed by the running daemon's rolling log.
- **Mid-term**
  - **macOS Continuity, Personal Hotspot & Private Relay diagnostics.** Surface when iCloud Private Relay, AWDL, or tethered hotspot state explains unexpected latency or routing shifts.
  - **Cellular / tethered iPhone link telemetry.** Expose carrier, radio generation, and signal bars when linked via Continuity or USB tethering.
  - **Linux `nl80211` backend.** Implement the `WiFiBackend` ABC over `nl80211` / BlueZ / `/proc/net/arp` so headless Linux boxes can run `diting daemon` and `diting stream`.
- **Further out**
  - **Dedicated always-on edge probe & hardware-assisted room sensing.** Pair a small stationary Linux + ESP32/CSI sensor node over Bonjour/relay for true monitor-mode RF capture and Tier-3+ room-presence sensing ([`docs/explainers/wifi-sensing.md`](docs/explainers/wifi-sensing.md)).

## Acknowledgements

- **IEEE OUI registries** (MA-L 24-bit, MA-M 28-bit, MA-S 36-bit) and **Bluetooth SIG assigned numbers** power local offline vendor and service decoding (`src/diting/data/`, refreshed via `scripts/refresh_ouis.py`).

## License

MIT. See [`LICENSE`](LICENSE).
