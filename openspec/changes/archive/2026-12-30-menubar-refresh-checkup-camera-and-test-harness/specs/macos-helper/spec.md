## ADDED Requirements

### Requirement: Menu Bar SHALL surface live Wi-Fi state immediately via event-driven watchers and in-process radio fallback
`diting.app` Menu Bar mode SHALL watch the runtime state directory (`~/.diting`) and configuration directory (`~/.config/diting`) via `DispatchSourceFileSystemObject` (`kqueue`) and subscribe to `CoreWLAN` interface events (`CWEventDelegate`), coalescing updates within 100 ms without relying solely on multi-second timers. When reading `MenuSnapshot`, `diting.app` SHALL merge `daemon-status.json` with an in-process `CoreWLAN` + `SCDynamicStore` live radio read so the popover and status item reflect the Mac's real Wi-Fi association (`ssid`, `rssi_dbm`, `link_state`) immediately even while `diting daemon` is starting, stopped, or has a stale status snapshot.

#### Scenario: Daemon status snapshot is warming up or stale while Mac is associated to Wi-Fi
- **WHEN** `diting.app` refreshes `MenuSnapshot` while the Mac is associated to SSID `"OfficeNet"` (`-56 dBm`) and `daemon-status.json` is not yet populated or older than 15 seconds
- **THEN** `MenuSnapshot` reports `isAssociated == true`, `ssid == "OfficeNet"`, and `rssiDbm == -56` rather than `(not associated)`

#### Scenario: Atomic rewrite of `daemon-status.json` wakes Menu Bar immediately
- **WHEN** `diting daemon` atomically replaces `daemon-status.json` in `DITING_STATE_DIR`
- **THEN** the directory file watcher triggers a snapshot refresh within 300 ms without waiting for a 5-second poll timer

### Requirement: Menu Bar SHALL run Room Privacy & Router Checkup inline without launching Terminal.app
Clicking the **Checkup** (`隐私体检`) control in `diting.app`'s Menu Bar popover SHALL keep the popover experience self-contained, invoke `diting checkup --duration 8s --json` asynchronously in the background, display an in-progress scanning indicator, and render the structured four-plane audit results (LAN cameras, Wi-Fi spy-camera APs, BLE personal trackers, and Router UPnP/NAT-PMP/DNS security) directly inside the popover with Re-run and Copy actions, rather than spawning `Terminal.app`.

#### Scenario: Inline Checkup completes and displays structured four-plane verdict
- **WHEN** the operator clicks `Checkup` in the Menu Bar popover and `diting checkup --duration 8s --json` returns JSON findings
- **THEN** `diting.app` does not launch `Terminal.app` and instead renders the verdict badge, per-plane summaries/findings, Re-run action, and Copy action inline inside the popover

### Requirement: Menu Bar popover layout SHALL render zero truncated control labels in English and Chinese and ship an automated `XCTest` harness
`helper/Package.swift` SHALL expose a testable `DitingAppCore` library target alongside the `diting-app` executable target and a `DitingMenuBarTests` `XCTest` suite (`swift test`). Every control button, badge, section title, and KPI label in `MenuBarPopoverView` SHALL fit within `DitingPopoverTheme.popoverWidth` without horizontal clipping or ellipsis truncation (`…`) in both English and Chinese, including the Launch-at-Login (`Auto-start` / `开机自启`) control, and expanding inline drawers (`Pairing`, `Checkup`) SHALL grow the popover height downward while holding width constant.

#### Scenario: Headless AppKit layout & truncation audit passes in EN and ZH
- **WHEN** `swift test` renders `MenuBarPopoverView` inside an AppKit `NSHostingView` across stopped, associated, redacted, disassociated, pairing-expanded, and checkup-expanded states in English and Chinese
- **THEN** every control label fits its laid-out bounds without unintended ellipsis truncation and value mutations produce distinct rendered bitmaps
