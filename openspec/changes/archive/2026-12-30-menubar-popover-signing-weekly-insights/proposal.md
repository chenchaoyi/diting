# Proposal — Menu Bar Popover Redesign, Native Pairing, Developer ID Signing & Notarization, and 7×24 Weekly Insights

## Why

After shipping the six-surface `diting` v3.0.0 architecture, four concrete product and engineering gaps remain:

1. **Menu Bar UI hierarchy & brand icon legibility**: `diting.app` currently renders a flat 14-item `NSMenu` with plain text rows and an `18×18 pt` square status item whose `72×56` pixel-art beast shrinks to a `14 pt` height (`6 pt` body). Benchmarking `gtmux`'s native macOS craft (`NSPopover` + structured SwiftUI sections + `autosaveName` + status-dot mark + pinned footer), `diting.app` needs a purpose-built instrument popover with clear spatial hierarchy, larger Retina-aligned pixel-beast mark (`22.5×16.25 pt` at `2.5 pt` per cell + live semantic status dot), and right-click context menu.
2. **Zero-Terminal Mobile Pairing in Menu Bar**: Pairing `diting-mobile` from the menu bar previously opened a `.command` script in `Terminal.app`. Users should be able to generate/rotate a pairing QR code, verify Relay reachability, copy the `diting-pair://` URI, toggle remote camera, and unpair directly inside `diting.app`.
3. **Direction A — Developer ID Code Signing & Apple Notarization**: Ad-hoc signing changes `diting.app`'s `cdhash` on every upgrade, forcing macOS TCC (`tccd`) to re-prompt for Location, Bluetooth, Camera, and Notifications. Signing `diting.app` (and frozen release binaries) with a stable `Developer ID Application` identity, Hardened Runtime entitlements, and `notarytool` + `stapler` notarization preserves TCC grants permanently across upgrades and eliminates Gatekeeper friction.
4. **Direction B — 7×24 Historical Network & Device Weekly Insights**: `diting daemon` continuously records `diting-outages.jsonl`, daily JSONL telemetry logs, and `diting-familiarity.json`, yet users lack an aggregated 7-day ISP stability score, WAN-vs-Wi-Fi fault attribution, time-of-day jitter pattern, and unfamiliar newcomer dwell report across CLI, Menu Bar, TUI, and Mobile.

## What Changes

- **Native SwiftUI Menu Bar Popover & Larger Status-Bar Mark (`helper/Sources/diting-tianer/`)**:
  - Upgrade the menu bar status item to `NSStatusItem.variableLength` (`autosaveName = "diting.statusItem"`), rendering the canonical `assets/logo-mark.svg` pixel beast at `2.5 pt` per cell (`22.5×16.25 pt` in a `25×18 pt` canvas) with an adaptive foreground and semantic live health dot (green = healthy, amber = redacted/warn, red = active outage/disassociated, muted = stopped).
  - Replace the flat `NSMenu` with an instant (`animates = false`) `384 pt` SwiftUI `NSPopover` organized into five disciplined zones: Header Bar, Live Connection & Radio KPIs, 7-Day Stability & Newcomer Insights, Native Mobile Companion & QR Pairing (`CIQRCodeGenerator`), and Pinned Action Footer (with right-click context menu & hidden `Edit` menu for `⌘C/⌘V`).
- **JSON Pairing CLI Contract (`diting companion pair --json` / `unpair --json`)**:
  - Add `--json` output mode to `diting companion pair` and `diting companion unpair` so `diting.app` and automation agents can mint/rotate or revoke encrypted channels cleanly without scraping ASCII QR art.
- **Developer ID Signing, Hardened Runtime Entitlements & Notarization (`helper/diting.entitlements`, `scripts/resolve_sign_id.py`, `scripts/notarize_macos.py`, `helper/build.sh`, `scripts/package_release.sh`, `.github/workflows/release.yml`)**:
  - Auto-resolve local `Developer ID Application` identity outside CI (with `DITING_ALLOW_ADHOC=1` / `-` fallback for tests and contributors without certs), apply minimal Hardened Runtime entitlements (`camera`, `bluetooth`, `location`, `automation.apple-events` for `diting.app`; PyInstaller runtime entitlements for frozen `diting`), and support `notarytool` submission + `stapler` validation both locally and in GitHub Actions tag releases when `MACOS_CERT_P12` + `MACOS_NOTARY_*` secrets are configured.
- **7×24 Weekly Network & Device Insights (`src/diting/weekly_report.py`, `diting report`, Daemon, Menu Bar, TUI, Companion `desktop_status.weekly_summary`, Mobile)**:
  - Synthesize a 7-day stability score (`0–100`, grade `A`–`D`), merged uptime %, fault attribution (`wan` ISP vs `router` gateway vs `wifi` local link), 7-day daily stability sparkline buckets, 24-hour local peak jitter/outage window, and unfamiliar/unconfirmed newcomer dwell rankings (`FamiliarityStore`).
  - Expose via `diting report [--days N] [--markdown] [--json]`, TUI diagnostics/report summary, `daemon-status.json`, Menu Bar Popover 7-day health section, and additive `weekly_summary` on Companion Protocol `v4` `desktop_status` rendered on `diting-mobile` `Remote -> Overview` and `Remote -> Security`.

## Surfaces

- **CLI**: New `diting report [--days N] [--markdown] [--json]` subcommand; `--json` flag added to `diting companion pair` and `diting companion unpair`.
- **TUI**: Surfaces 7-day stability grade, uptime %, and peak jitter window in Diagnostics / status summary without spawning extra timers.
- **Daemon**: Computes cached (60s TTL) `weekly_summary` into `daemon-status.json` and `desktop_status` companion heartbeats; hot-reloads pairing rotations triggered from Menu Bar.
- **Menu Bar**: Redesigned SwiftUI `NSPopover`, larger `25×18 pt` Retina-aligned pixel-beast icon with live health dot, native `CIQRCodeGenerator` QR pairing/rotation/copy/unpair flow, and 7-day stability & newcomer dwell panel; signed with Developer ID + Hardened Runtime when available.
- **Relay**: No Worker code or D1 schema change required (blind ciphertext relay forwards additive `v4` `desktop_status.weekly_summary` transparently).
- **Mobile**: Re-vendors updated `companion-protocol` (`desktop_status` schema + fixtures + manifest) and renders the 7-Day Mac Network Health & Unfamiliar Device Dwell summary on `Remote -> Overview` and `Remote -> Security`.

## Non-goals

- Redesigning the pixel-art beast geometry in `assets/logo-mark.svg` (geometry stays strictly canonical; only point scaling and status-dot badge change).
- Requiring an Apple Developer certificate for `make check` or external contributor dev builds (`DITING_ALLOW_ADHOC=1` / fallback to `-` remains seamless).
- Bumping `companion-protocol` to major `v5` (`weekly_summary` is strictly optional/additive on `v4` `desktop_status`).
