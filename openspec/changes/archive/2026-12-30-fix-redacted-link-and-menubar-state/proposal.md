# Proposal: Fix TCC-Redacted Link State & Menu Bar Companion State Discovery

## Why

Live end-to-end verification of `diting daemon` and `diting.app` on macOS uncovered two real-environment defects:
1. When macOS Location Services redacts `Connection.ssid` to `None` while Wi-Fi is actively associated (`rssi_dbm = -47`, `router_ip = "11.10.128.1"`), `CaptureEngine.snapshot_status()` and `CaptureEngine._wifi_consumer()` checked `if (conn and conn.ssid)` instead of `if conn is not None`, reporting `"link_state": "disassociated"` in `daemon-status.json` / v4 `desktop_status` and feeding a false disassociation outage to `OutageTracker`.
2. When `diting daemon` is stopped, `MenuBarController.swift` fell back to `~/.diting/companion.json` (`channel_id`) rather than the canonical `~/.config/diting/diting-companion.json` (`channel`), and rendered `Wi-Fi: (not associated)` whenever `ssid` was `nil` even if `link_state == "associated"`.

## What Changes

- Use `conn is not None` for `link_state` in `CaptureEngine.snapshot_status()`, `CaptureEngine._wifi_consumer()`, and `DitingApp` `ConnectionUpdate` outage tracking, and suppress duplicate TUI `OutageStore` file writes while `diting daemon` is active.
- Refresh `daemon-status.json` immediately (`0.2s` warm-up tick) after `CaptureEngine._setup()` initializes `_companion_sink` and `startup_conn`.
- Update `MenuBarController.swift` to read `DITING_COMPANION_STATE` / `~/.config/diting/diting-companion.json` (`channel`) and display `Wi-Fi: (SSID hidden)` + RSSI/RTT when associated under TCC redaction.

## Surfaces

- **CLI**: `diting daemon status` and `diting outages` now report accurate `link_state: "associated"` and zero false disassociation outages under Location TCC redaction.
- **TUI**: `DitingApp` wires `observe_link_state(conn is not None)` and suppresses duplicate `OutageStore` disk writes when `diting daemon` is active.
- **Daemon**: `CaptureEngine` and `run_daemon_async` emit accurate `link_state: "associated"` in `daemon-status.json` and v4 `desktop_status` heartbeats even when `ssid` is redacted.
- **Menu Bar**: `diting.app` discovers `~/.config/diting/diting-companion.json` when daemon is stopped and renders redacted-SSID Wi-Fi signal/RTT accurately.
- **Relay**: Unchanged — wire schema unchanged.
- **Mobile**: Receives accurate `desktop_status.link_state == "associated"` from paired Macs whose `diting.app` has not yet been granted Location TCC.
