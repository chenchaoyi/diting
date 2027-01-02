## ADDED Requirements

### Requirement: Notifications and push summaries SHALL use plain-language conclusions without raw probe IPs or protocol jargon
Desktop local notifications (`_watchdog.py`), insight summaries (`insights.py`), companion push summaries (`push_summary.py`), and Relay fallback doorbells (`relay/src/apns.js`) SHALL translate network targets (`wan` / `router`), wireless threat codes (`evil_twin`, `deauth_storm`, `security_downgrade`, `follows_you`, `latency_without_loss`, `band_steering`), and LAN/BLE device labels into plain-language EN/ZH copy without exposing raw probe/gateway IPv4 addresses, raw BSSID hex, or untranslated protocol jargon.

#### Scenario: WAN packet loss and unfamiliar LAN device omit raw probe and host IPs
- **WHEN** a `loss_burst` (`target="wan", target_ip="223.5.5.5"`) or an unnamed randomized-MAC `lan_host_seen` event is formatted for desktop notification or companion push summary in English or Chinese
- **THEN** the rendered title, subtitle, and body describe the Internet connection or friendly device identity without exposing `223.5.5.5` or raw IPv4/MAC fallback strings

### Requirement: Clicking a macOS notification banner SHALL open the matching Menu Bar drawer
`diting.app` SHALL attach structured `userInfo` routing metadata when posting `UNNotificationRequest`s and handle notification activation via `UNUserNotificationCenterDelegate` by opening the Menu Bar popover directly to `Device Review`, `Security Checkup`, or `Activity & Outage Log`.

#### Scenario: Clicking a security or new-device macOS banner opens the corresponding drawer
- **WHEN** a user clicks a macOS notification posted for a new home Wi-Fi device or a security insight
- **THEN** `diting.app` opens the Menu Bar popover and activates the `Device Review` or `Security Checkup` drawer respectively
