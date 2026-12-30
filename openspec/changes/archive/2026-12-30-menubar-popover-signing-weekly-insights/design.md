# Design — Menu Bar Popover, Native Pairing, Developer ID Signing & Notarization, and 7×24 Weekly Insights

## 1. Native Menu Bar Architecture (`helper/Sources/diting-tianer/`)

### Status Item Mark & Sizing (`StatusItemIcon.swift` / `MenuBarController.swift`)
- **Problem**: `makeDitingTemplateIcon()` previously drew `assets/logo-mark.svg` (`72×56`) into an `18×18 pt` square (`0.25 pt/unit`), yielding a `14 pt`-tall mark whose torso was only `6 pt` high inside the `22 pt` macOS menu bar, and used `NSStatusItem.squareLength` with no `autosaveName`.
- **Design**:
  - Switch to `NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)` with `statusItem.autosaveName = "diting.statusItem"`.
  - Draw the exact `logo-mark.svg` rectangles at **`0.3125 pt/unit` (`2.5 pt` per 8-unit cell = exact `5 px` on 2× Retina)** → `22.5 × 16.25 pt` beast inside a **`25 × 18 pt`** canvas (`1 pt` left inset, `0.875 pt` vertical centering, extra `1.5 pt` right headroom for the status dot).
  - Render as a non-template appearance-aware image (`isTemplate = false`, inspecting `button.effectiveAppearance` `.darkAqua` vs `.aqua`) so the beast adopts crisp menu-bar white/black (`0.92` alpha when running, `0.48` alpha when daemon stopped) while supporting a **`5.5 pt` semantic status dot** (with `1 pt` contrast halo) at top-right:
    - `#98E024` / `#22C55E` (green): daemon running, Wi-Fi associated, no active warning.
    - `#FEA62B` (brand amber): daemon running, SSID redacted (TCC needed) or unconfirmed devices / recent outage alert.
    - `#F4005F` / `#EF4444` (red): daemon running, Wi-Fi disassociated or high WAN loss (`>= 20%`).
    - No dot (dimmed beast): daemon stopped.
  - Left-click toggles `NSPopover` (`popover.animates = false`, `popover.behavior = .transient`, `NSHostingController` with `sizingOptions = [.preferredContentSize]`); right-click / Ctrl-click attaches a transient context `NSMenu` (`Open TUI…`, `Permissions Setup…`, `Quit diting`) for that click only.
  - Install a hidden standard `Edit` `NSMenu` (`⌘X/⌘C/⌘V/⌘A`) so selectable text and copy shortcuts work inside this `LSUIElement` app.

### Five-Zone Instrument Popover (`MenuBarPopoverView.swift`, `384 pt` width)
Honoring `docs/design/diting-design/README.md` (dark instrument palette `#121212` / `#1e1e1e` / `#262626`, `#fea62b` 1px accent borders, monospaced numeric readouts, zero emoji, parenthesised italic empty states, 4pt spacing grid with symmetrical vertical padding):
1. **Header Bar (`12pt × 16pt`)**: Orange pixel-beast mark + `diting` (`14pt` monospaced bold) + live status capsule (`[running · office]` / `[stopped]`), plus compact header actions (`Pair QR`, `Start/Stop Daemon`, `TUI`).
2. **Connection & Radio Panel**:
   - Running: SSID (or `(ssid protected — grant location)` button opening Permissions Setup) + scene badge, 3-column monospaced KPI grid (`RSSI dBm`, `Gateway ms`, `WAN ms / loss%`), and inventory strip (`LAN N · BLE M · unconfirmed K`).
   - Stopped: `(daemon stopped — background monitoring paused)` + prominent `Start daemon` action button.
3. **7-Day Network Health & Insights Panel**:
   - Displays `Score 98/100 [A] · Uptime 99.98%`, 7-day daily stability mini-bars, fault attribution (`ISP/WAN · Router · Wi-Fi`), peak jitter window (`Peak 14:00–16:00` or `(no recurring jitter window)`), newcomer/unconfirmed device summary, and `Copy 7d report` button (`diting report --markdown`).
4. **Mobile Companion & Inline Native Pairing Panel**:
   - Shows paired status (`paired · <relay host>` or `(not paired)`) + `Remote camera` toggle (`diting companion camera on|off --json`).
   - Clicking `Pair phone` / `Rotate QR` runs `diting companion pair --json` on a background queue, renders a crisp `156×156 pt` nearest-neighbor QR code via `CIFilter(name: "CIQRCodeGenerator")` on a high-contrast white quiet zone, probes `<relay_url>/healthz` for live reachability (`Reachable` / `Unreachable`), provides a full-width `Copy pairing link` button (`Copied` feedback), and offers a two-step `Unpair` confirmation (`diting companion unpair --json`).
5. **Pinned Footer Bar (`10pt × 16pt`)**:
   - `Open TUI` · `Run checkup` on the left; `Login item` toggle, `Permissions`, version tag (`v3.x`), and `Quit` on the right.

Note: `helper/Package.swift` bumps deployment target from `.macOS(.v11)` to `.macOS(.v13)` (matching `install.sh` & SwiftUI `NSHostingController.sizingOptions` / modern SwiftUI primitives; all supported Intel/Apple Silicon macOS 13+ hosts remain supported).

## 2. Direction A — Developer ID Code Signing & Notarization

- **`helper/diting.entitlements`**:
  - `com.apple.security.device.camera = true` (required by Hardened Runtime for `AVFoundation` `camera-snap`)
  - `com.apple.security.device.bluetooth = true` (required by Hardened Runtime for `CoreBluetooth`)
  - `com.apple.security.personal-information.location = true` (required by Hardened Runtime for `CoreLocation` / unredacted `CoreWLAN`)
  - `com.apple.security.automation.apple-events = true` (required by Hardened Runtime when launching Terminal scripts)
- **`scripts/pyinstaller.entitlements`**:
  - `com.apple.security.cs.allow-unsigned-executable-memory = true`
  - `com.apple.security.cs.disable-library-validation = true`
  (standard PyInstaller Hardened Runtime entitlements so bundled `libpython3.11.dylib` and `.so` extensions load cleanly when signed with `--options runtime`).
- **`scripts/resolve_sign_id.py`**:
  - Pure, unit-tested resolver: respects `DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-` (returns empty = ad-hoc), explicit `DITING_CODESIGN_IDENTITY`, `CI` default ad-hoc when unset, and local keychain auto-discovery of `"Developer ID Application: ..."` matching any existing installed `diting.app` `TeamIdentifier`.
- **`helper/build.sh` & `scripts/package_release.sh`**:
  - Sign nested Mach-O binaries **inside-out** (never `codesign --deep`) with `--force --options runtime --timestamp --entitlements ...` when a Developer ID identity is resolved, followed by `codesign --verify --strict --verbose=2`.
- **`scripts/notarize_macos.py` & `.github/workflows/release.yml`**:
  - Submits archive via `xcrun notarytool submit --wait --output-format json` using either `DITING_NOTARY_PROFILE` or `DITING_NOTARY_KEY` / `_KEY_ID` / `_ISSUER`, staples `diting.app` (retrying only transient `-1005` ticket fetch drops), and validates with `xcrun stapler validate`.
  - `.github/workflows/release.yml` imports `MACOS_CERT_P12` + `MACOS_CERT_PASSWORD` and configures `MACOS_NOTARY_*` automatically whenever configured in repository secrets, and `scripts/notarize_release_tarballs.sh` allows one-command local notarization & release upload fallback.

## 3. Direction B — 7×24 Weekly Network & Device Insights (`src/diting/weekly_report.py`)

- **Inputs**:
  1. `OutageStore` (`diting-outages.jsonl`): sustained `wifi`, `router`, `wan` outages.
  2. Daily JSONL event logs (`~/.diting/logs/diting-YYYY-MM-DD.jsonl` and CWD fallback): `latency_spike`, `loss_burst`, `roam`, `rf_stir` counts & timestamps over the window (bounded line streaming so multi-megabyte logs parse in `< 30 ms`).
  3. `FamiliarityStore` (`diting-familiarity.json`): entities seen within the window, `first_seen_ever >= cutoff` newcomers, unconfirmed LAN hosts (`kind == "lan"` and `not rec.trusted` and `rec.trust_state != "confirmed"`), ranked by `(len(days_in_window), dwell_ewma_s, total_sightings)`.
- **Scoring (`0..100`, Grade `A`/`B`/`C`/`D`)**:
  - Starts from `100.0`:
    - Downtime penalty: up to `45` pts scaled by downtime ratio (`1%` downtime = `-15` pts, `>=3%` = `-45` pts).
    - Outage count penalty: `-3` pts per `wan`/`router` outage, `-2` pts per `wifi` disassociation (capped at `-30` pts).
    - Latency spike / burst penalty: `-0.5` pt per `latency_spike` (capped at `-15` pts) + `-1.5` pts per `loss_burst` without full outage (capped at `-10` pts).
  - Clamped to `0..100` integer: `>= 90 -> "A"`, `>= 75 -> "B"`, `>= 60 -> "C"`, `< 60 -> "D"`.
- **Peak Jitter / Outage Window**:
  - Accumulates weighted problem score into 24 local-hour buckets (`0..23`: `outage_overlap_s / 10 + 3 * loss_burst + 1 * latency_spike`). Finds the maximum contiguous 2-hour window `(h, (h+1)%24)`; emits `"HH:00-HH:00"` only when that 2-hour window holds `>= 3` problem units and `>= 35%` of total problem weight (preventing noisy claims on near-zero data!).
- **Daemon & Companion Sync**:
  - `Daemon` caches `compact_weekly_summary()` for `60s` (`_weekly_cache_mono`), writing it into `daemon-status.json["weekly_summary"]` and `desktop_status["weekly_summary"]`.
  - Protocol regeneration (`python -m diting.companion.protocol._generate` + `make sync-mobile`) keeps `wifiscope` and `diting-mobile` 100% synchronized.
