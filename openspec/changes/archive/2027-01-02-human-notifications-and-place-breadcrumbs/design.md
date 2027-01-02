# Design — Human-Friendly Notifications, macOS Deep-Links & Ordered Place Breadcrumbs

## Structured Notification Payload & macOS Drawer Routing

1. `notify_content(payload: dict) -> dict[str, Any]` in `src/diting/_watchdog.py` produces `{title, subtitle, body, identifier, user_info}` while `notify_message(payload)` remains as a backwards-compatible string helper returning the humanized message.
2. `user_info` carries `{drawer: "devices" | "checkup" | "history", category: "devices" | "security" | "network" | "outages", event_type, code}` serialized via `--subtitle` and `--user-info` to `diting-app notify` (`StatusAndNotify.swift`), which passes `DITING_NOTIFY_SUBTITLE` and `DITING_NOTIFY_USER_INFO` into `UNMutableNotificationContent`.
3. `DesktopAppDelegate` (`MenuBarController.swift`) sets `UNUserNotificationCenter.current().delegate = self` on launch. In `userNotificationCenter(_:didReceive:withCompletionHandler:)`, it calls `menuBar?.routeNotificationClick(userInfo:)`, opening the popover and dispatching `viewModel.openDrawerForNotification(drawer:category:)`.

## Additive Wire Fields & Ordered Epoch Places

1. `_schema_spec.py` adds optional `alias`, `device_class`, `upnp_friendly_name` on `lan_host_seen` / `lan_host_left` / `lan_host_dhcp_rotation` and optional `trust_key` on `ble_device_seen`. Because all added fields are `optional`, older consumers tolerate them and `manifest.json` stays reproducible via `python -m diting.companion.protocol._generate` + `make sync-mobile`.
2. `ThreatEngine` (`src/diting/threats.py`) maintains `_epoch_places: dict[int, dict[str, str]]` updated on `link_state(associated)`, `roam`, and `network_change` (recording `{epoch, ssid, scene, ts}` without raw IP/BSSID), and attaches `places: [...]` + `trust_key` (when non-rotating) into `follows_you` `detail` (which is already typed as open `obj` inside the E2EE `SecretBox` envelope).
