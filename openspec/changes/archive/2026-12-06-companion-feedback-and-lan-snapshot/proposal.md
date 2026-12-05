# Change: Mobile feedback control loop (`familiarity.trust` / `alert.mute`) and desktop LAN snapshot sync

## Why

Phase 4B closes two high-leverage desktop↔mobile loops over the existing v3 encrypted relay without requiring any Cloudflare Worker relay deploy:
1. Mobile users currently see desktop newcomer/anomaly alerts passively — they cannot mark a familiar device as trusted or mute a noisy alert from their phone so the desktop's `FamiliarityStore` and `PushPolicy` learn immediately.
2. iOS and Android restrict local ARP tables, leaving `diting-mobile`'s LAN view without MAC addresses, OUI vendor lookup, or desktop-inferred device classes even when the user's Mac is on the same subnet.

## What Changes

- Extend `companion-protocol` additively (still v3, zero relay change):
  - Allow `"familiarity.trust"` and `"alert.mute"` in `command.schema.json` and `messages.py:validate_command()`.
  - Add `"objarray"` field tag and `"lan_snapshot"` wire event (`subnet`, `gateway_ip`, `hosts`, optional `ssid`) in `_schema_spec.py` / `events_schema.py` / `_generate.py`, regenerating canonical schemas, golden fixtures, and `manifest.json`.
- Extend `FamiliarityStore` (`src/diting/familiarity.py`) with backward-compatible `trusted` and `muted_until` fields plus `mark_trusted()`, `is_trusted()`, `mute()`, and `is_muted()`; trusted entities classify as `habitual` and muted codes/targets are suppressed by `PushPolicy`.
- Extend `CameraSessionDriver` (`src/diting/companion/camera.py`), `CompanionSink` (`sink.py`), and `companion/runtime.py` to dispatch replay-safe `familiarity.trust` and `alert.mute` commands (even when `camera_enabled` is false if a feedback handler is wired) and add `CompanionSink.offer_silent()` (zero APNs doorbell push) for silent sync events.
- Add `src/diting/companion/lan_bridge.py` (`build_lan_snapshot_payload`, `LanSnapshotThrottle`) and wire it into `tui/app.py` and `capture.py` when paired.

## Impact

- Affected specs: `companion-protocol`, `companion-bridge`, `familiarity-store`
- Affected code: `src/diting/companion/protocol/*`, `src/diting/familiarity.py`, `src/diting/companion/{push_policy,sink,camera,runtime,lan_bridge}.py`, `src/diting/tui/app.py`, `src/diting/capture.py`, `tests/test_companion_feedback_and_lan.py`
