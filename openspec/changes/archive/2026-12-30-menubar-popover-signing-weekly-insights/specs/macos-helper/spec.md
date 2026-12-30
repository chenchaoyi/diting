# macos-helper Delta Specification

## ADDED Requirements

### Requirement: Menu Bar mode SHALL present a structured SwiftUI popover, Retina-scaled brand status item, and native QR pairing
When launched in resident Menu Bar mode (no CLI subcommand and no `--setup` flag), `diting.app` SHALL register an `NSStatusItem` with `autosaveName = "diting.statusItem"` and render the canonical `assets/logo-mark.svg` pixel-art beast at `2.5 pt` per 8-unit cell (`22.5×16.25 pt` within a `25×18 pt` status-bar canvas) plus a live semantic health indicator dot when `diting daemon` is running. Left-clicking the status item SHALL toggle a non-animated (`animates = false`) SwiftUI `NSPopover` organized into Header, Live Connection & Radio KPIs, 7-Day Stability & Newcomer Insights, Mobile Companion Native Pairing, and Pinned Footer zones; right-clicking (or Control-clicking) SHALL open a compact context menu including Quit. Inside the Mobile Companion zone, the user SHALL be able to generate or rotate a pairing channel (`diting companion pair --json`), render the `diting-pair://` URI as a crisp nearest-neighbor QR image via `CIQRCodeGenerator`, probe Relay `/healthz` reachability, copy the pairing URI to the clipboard, toggle Remote Camera, and unpair without launching `Terminal.app`.

#### Scenario: Left-click opens structured popover and right-click opens context menu
- **WHEN** `diting.app` is running as the sole Menu Bar instance (`menubar.lock` held)
- **THEN** left-clicking the status item toggles the SwiftUI `NSPopover` without Dock flash, and right-clicking presents the compact context menu with `Quit diting`

#### Scenario: Native QR pairing inside Menu Bar without Terminal
- **WHEN** the user clicks `Pair Phone` (or `Rotate Code`) in the Menu Bar popover
- **THEN** `diting.app` invokes `diting companion pair --json`, displays the crisp `CIQRCodeGenerator` QR image and copyable `diting-pair://` URI inline, probes `<relay_url>/healthz`, and updates pairing status live while the running daemon hot-reloads the new channel
