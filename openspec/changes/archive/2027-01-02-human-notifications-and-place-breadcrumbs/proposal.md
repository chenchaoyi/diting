# Proposal — Human-Friendly Notification Copy, macOS Notification Drawer Deep-Links & Ordered Place Breadcrumbs

## Why

Following `v3.4.0` (which fixed notification frequency and monochrome visual hierarchy), end-to-end notification copy and tap routing across Desktop, Menu Bar, and Relay still exhibit three user-facing gaps:
1. **Raw IP addresses, hex BSSIDs, and untranslated jargon in notifications**:
   - `_watchdog.py` interpolates raw wire enums (`"wan"`, `"router"`) directly into localized banners (`"wan 延迟偏高：248.5 ms"`) under a generic `"diting"` title with no subtitle, exposes raw BSSID hex + `σ dB` on unnamed `rf_stir` alerts, and never fires `lan_host_seen` from `CaptureEngine` / `DitingApp` even when `desktop_banners` is opted in.
   - `companion/push_summary.py` checks `target_ip` before `target`, exposing probe IPs (`"223.5.5.5 丢包：60%"`) and falling back to raw LAN IPs/MACs (`"Wi-Fi 新设备：192.168.1.128"`) because `EventLogger.emit_lan_host_seen` omits `alias`, `device_class`, and `upnp_friendly_name`.
   - `insights.py` / `i18n.py` expose untranslated technical jargon (`"疑似 evil twin"`, `"疑似 deauth 风暴"`, `"延迟抖动但无丢包 —— 可能是抖动"`), omit device names from `follows_you`, and `relay/src/apns.js` falls back to raw English category codes (`"New lan activity"`, `"New insight activity"`).
2. **Dead-end macOS notification banner clicks**: `StatusAndNotify.swift` attaches zero `userInfo`, and `DesktopAppDelegate` in `MenuBarController.swift` does not implement `UNUserNotificationCenterDelegate`, so clicking a macOS alert banner never opens the matching `Device Review`, `Security Checkup`, or `Activity & Outage Log` drawer in `diting.app`.
3. **Opaque `follows_you` location count & non-trustable HMAC IDs**: `ThreatEngine` (`threats.py`) stores only an integer `_epoch` counter (discarding the `(ssid, scene, ts)` places where a device followed the user) and emits only `sid:...` in `follows_you.detail.identifier` without a `trust_key`, preventing 1-tap trust/ignore from mobile notifications and detail sheets.

## What Changes

- **Plain-Language Notification Copy & Rich Device Context (`_watchdog.py`, `push_summary.py`, `insights.py`, `i18n.py`, `event_log.py`, `_schema_spec.py`, `relay/src/apns.js`)**:
  - Localizes `target` (`wan` → `Internet` / `外网连接`, `router` → `Home router` / `家里路由器`), removes probe/gateway raw IPs and BSSID hex from consumer notification banners, cleans corporate OUI & `.local` suffixes, and rewrites insight summaries in plain language (`evil_twin`, `deauth_storm`, `security_downgrade`, `follows_you` naming the device, `latency_without_loss`, `band_steering`).
  - Adds optional `alias`, `device_class`, and `upnp_friendly_name` to `lan_host_seen` / `lan_host_left` / `lan_host_dhcp_rotation` and optional `trust_key` to `ble_device_seen` in `_schema_spec.py` + `EventLogger`, regenerates `companion-protocol`, and wires `first_time` `lan_host_seen` into `CaptureEngine._notify` / `DitingApp._maybe_notify` (still respecting `NotificationPrefsStore`, where `desktop_banners` defaults to `false`).
  - Replaces raw category fallbacks in `relay/src/apns.js` (`New lan activity`) with plain human-readable titles/bodies (`Home Wi-Fi device update`, `Security check alert`, etc.) and localized APNs `loc-key` hints.
- **macOS Notification Click -> Menu Bar Drawer Deep-Linking (`StatusAndNotify.swift`, `MenuBarController.swift`, `MenuBarPopoverView.swift`)**:
  - Extends `diting-app notify` with `--subtitle` and `--user-info <json>` (`drawer`, `category`, `event_type`, `code`), implements `UNUserNotificationCenterDelegate` on `DesktopAppDelegate`, and routes banner clicks directly into `Device Review`, `Security Checkup`, or `Activity & Outage Log` (filtered to the matching category).
- **Ordered Place Breadcrumbs & Trustable `follows_you` (`threats.py`)**:
  - Records ordered epoch place context (`ssid`, `scene`, `ts`) in `ThreatEngine` so `follows_you.detail.places` carries the sequence of named networks/scenes alongside `locations`, and attaches `trust_key` (`ble:fp:...` / `ble:...`) when a non-rotating BLE fingerprint is available.

## Surfaces

- **CLI**: `diting monitor --notify` and `diting history` emit humanized alert copy without raw `"wan"`/`"router"` tokens or raw probe IPs.
- **TUI**: `DitingApp` `--notify` shares structured `notify_content` and humanized insight summaries.
- **Daemon**: Enriches `lan_host_seen` & `ble_device_seen` wire payloads with friendly labels/classes/trust keys and ordered `follows_you.detail.places`.
- **Menu Bar**: `diting.app` conforms to `UNUserNotificationCenterDelegate`, opening the popover and jumping directly to `Device Review`, `Security Checkup`, or `Activity & Outage Log` when a macOS notification is clicked.
- **Relay**: `relay/src/apns.js` replaces raw internal category tokens (`New lan activity`) with human-readable doorbell fallback copy.
- **Mobile**: Paired with `diting-mobile` change `2027-01-02-friendly-notifications-deeplink-and-place-map` (syncs updated `companion-protocol` schemas/manifest, consumes `alias`/`device_class`/`trust_key`/`places`, fixes cold/warm deep-linking, upgrades `EventDetailSheet`, and adds opt-in on-device Geo-Place Matching + MapKit trail view).
