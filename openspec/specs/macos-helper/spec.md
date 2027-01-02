# macos-helper Specification

## Purpose

Defines the contract for the Swift helper bundle (`diting-tianer.app`)
that owns the macOS TCC permissions diting needs and exposes a
subprocess interface to the Python TUI. Without the helper, macOS 14.4+
redacts SSID / BSSID in CoreWLAN scans (no Location Services grant for
a Terminal-launched Python process) and refuses to enter
`CBManagerStatePoweredOn` on the BLE side. The helper is the *only*
component that holds those grants and brokers data to Python via stdin
/ stdout.

## Requirements

### Requirement: The helper SHALL ship as an `.app` bundle whose cdhash holds the user's TCC grants
The helper SHALL be installed in-tree at `helper/diting-tianer.app`
and SHALL NOT be moved to `/Applications/` after a TCC grant. macOS
TCC keys grants by code-design hash (cdhash); copying or moving the
bundle changes the cdhash and forces the user to re-grant
Location Services and Bluetooth permissions.

#### Scenario: First-time install
- **WHEN** the user runs `./helper/build.sh` and then `open helper/diting-tianer.app`
- **THEN** macOS shows the Location Services + Bluetooth prompts and the user clicks Allow once each

#### Scenario: Bundle moved to /Applications
- **WHEN** the user copies the bundle to `/Applications/` after granting permission
- **THEN** the copy has a different cdhash and requires fresh grants — diting re-prompts via the helper auto-launch path

### Requirement: The helper SHALL expose discrete subcommands as the only Python integration surface
The helper SHALL respond to `wifi-scan`, `ble-scan`, `bluetooth-status`, and `notify` subcommands. Python invokes the helper as a subprocess and reads JSON or JSONL from stdout (or a temp file for the LaunchServices-mediated `wifi-scan` path); no shared memory, no socket, no file drop. Process termination is the unambiguous "scan finished" / "notification sent" signal.

#### Scenario: Wi-Fi scan
- **WHEN** Python runs `diting-tianer wifi-scan`
- **THEN** the helper performs one CoreWLAN scan, prints one JSON object to stdout (schema-versioned), and exits with code 0

#### Scenario: BLE long-running scan
- **WHEN** Python runs `diting-tianer ble-scan`
- **THEN** the helper streams JSONL advertisement events to stdout indefinitely until Python sends SIGTERM

#### Scenario: Bluetooth permission probe
- **WHEN** Python runs `diting-tianer bluetooth-status`
- **THEN** the helper exits 0 if granted, 3 if denied/unauthorized

#### Scenario: Notification send
- **WHEN** Python runs `diting-tianer notify --title T --body B`
- **THEN** the helper posts a UserNotification under the bundle's identity (icon = diting logo) and exits 0 within 3 seconds, best-effort

### Requirement: Output JSON SHALL carry an explicit `schema` integer for the wifi-scan response
The wifi-scan JSON payload SHALL include `"schema": <int>` at top level.
Consumers SHALL accept any schema version and tolerate added fields;
the helper SHALL bump the schema only when fields are removed or
renamed, never when fields are added.

#### Scenario: Older Python reading newer schema
- **WHEN** the bundled Python parses a `schema=5` payload that adds a `xyz` field
- **THEN** the parser ignores `xyz` and consumes every previously-known field

#### Scenario: Field rename (rare)
- **WHEN** the helper renames `country_code` to `cc` in a future release
- **THEN** the schema integer increments and Python emits a "helper too new, please upgrade" error rather than silently producing wrong output

### Requirement: The BLE scan stream SHALL emit one JSON object per advertisement
Each line of `ble-scan` stdout SHALL be a single JSON object terminated
with `\n`. The JSONL stream SHALL be safely tail-able and pipe-friendly:
no embedded newlines, no partial-write framing, no stderr noise on the
hot path. Connected-peripheral-list snapshots SHALL be emitted as
separate JSON objects identified by `"connected_snapshot": true`.

#### Scenario: Tail of helper output
- **WHEN** a user runs `diting-tianer ble-scan | jq .`
- **THEN** every advertisement renders as a valid pretty-printed JSON object

#### Scenario: Pipe to head
- **WHEN** a user runs `diting-tianer ble-scan | head -n 10`
- **THEN** the helper is killed with SIGPIPE after head closes its stdin and does not hang

### Requirement: BLE advertisement objects SHALL plumb the `CBAdvertisementData` dict fields needed by downstream decoders
The helper SHALL emit, for each advertisement received from
CoreBluetooth's `centralManager(_:didDiscover:advertisementData:rssi:)`
callback, the following raw fields when CoreBluetooth provides them:

- `id` — peripheral UUID
- `rssi_dbm` — int (omitted when CoreBluetooth's 127 sentinel
  appears, or when the value is implausible >= 0 dBm)
- `is_connectable` — bool
- `name` — local name when present
- `service_uuids` — list of strings, when present
- `manufacturer_id` + `manufacturer_hex` — when manufacturer-specific
  data is present (>= 2 bytes)
- `service_data` — `{uuid: hex_string}`, when present (schema-4+)
- `tx_power_dbm` — int, when present (schema-4+)
- `solicited_service_uuids` — list of strings, when present (schema-4+)
- `overflow_service_uuids` — list of strings, when present (schema-4+)

The helper SHALL NOT duplicate protocol-level classification (`type` /
`device_class`) in Swift; Python's `diting.ble.detect_advertisement()`
owns canonical advertisement classification from the raw fields above
(while continuing to tolerate optional `type` / `device_class` fields
from older helper bundles).

Fields not present in the advertisement SHALL be omitted from the JSON
object, NOT emitted with null / empty-string sentinels.

#### Scenario: Advertisement with full fields
- **WHEN** an iPhone broadcasts a Nearby Info packet (cid 76, type 0x10)
- **THEN** the helper emits `id`, `rssi_dbm`, `is_connectable`, `manufacturer_id=76`, `manufacturer_hex`, and `tx_power_dbm` (when reported), omitting `type` and `device_class`, and Python's `ble.py` classifies `device_class="iPhone"` from `manufacturer_hex`

#### Scenario: Service-only beacon
- **WHEN** an Eddystone beacon broadcasts service-data on FEAA without a manufacturer-specific data field
- **THEN** the JSON object contains `service_uuids=["FEAA"]` and `service_data={"FEAA": "<hex>"}` and OMITS `manufacturer_id` / `manufacturer_hex`

### Requirement: Connected-peripheral snapshots SHALL come from `IOBluetoothDevice.pairedDevices()`, not CoreBluetooth
The helper SHALL enumerate connected peripherals via the legacy
`IOBluetoothDevice` Objective-C bridge, NOT
`CBCentralManager.retrieveConnectedPeripherals(...)`. CoreBluetooth's
roster excludes system-paired keyboards / mice / headphones — exactly
the peripherals users most want to see in the BLE panel.

#### Scenario: Mac with a paired Magic Keyboard and AirPods
- **WHEN** the helper emits a connected snapshot
- **THEN** both the Magic Keyboard and AirPods appear in the snapshot's `ids` list, even though CoreBluetooth would have returned an empty roster

#### Scenario: Connected peripheral identifier format
- **WHEN** the helper emits a connected entry
- **THEN** the `id` field is a colon-separated lowercase BT MAC (`38-09-fb-0b-be-60` style with dashes), NOT a 128-bit per-host UUID

### Requirement: The helper SHALL be auto-detectable from the Python side without configuration
The Python `_helper.find_helper()` SHALL locate the helper bundle
without the user having to set `PATH` or env vars. The function
SHALL search the following locations in order, returning the first
hit:

1. `DITING_HELPER` env var (full path to the bundle OR the binary
   inside it) — escape hatch for contributors testing a non-default
   build location
2. `<repo>/helper/diting-tianer.app` relative to the source root —
   in-place developer build picked up automatically when `diting`
   is run via `uv run` from a repo checkout
3. `/Applications/diting-tianer.app` — back-compat for users who
   moved the bundle into `/Applications` before the in-place flow
   was the recommended developer path
4. `~/Applications/diting-tianer.app` — same back-compat for
   users who installed to their personal Applications folder
5. `~/Library/Application Support/diting/diting-tianer.app` —
   the install location used by the curl-bash one-line installer

Search order MUST keep the in-repo dev build first so contributors
running `uv run diting` from a checkout always pick up their
freshly-`make helper`ed bundle even if they also have the
one-line installer's copy in place.

#### Scenario: Developer with both a repo checkout and a one-line install
- **WHEN** a contributor has both `<repo>/helper/diting-tianer.app` (from `make helper`) and `~/Library/Application Support/diting/diting-tianer.app` (from the curl-bash installer)
- **THEN** `find_helper()` returns the in-repo path; the Application Support copy is shadowed

#### Scenario: End user with only the one-line install
- **WHEN** a user has no repo checkout, no /Applications copy, only `~/Library/Application Support/diting/diting-tianer.app`
- **THEN** `find_helper()` returns the Application Support path

#### Scenario: Pip install without source AND without a one-line install
- **WHEN** diting is installed via `pip install diting` (no source tree) and the helper bundle is not present at any of the five search locations
- **THEN** `find_helper()` returns `None`, and the BLE / Wi-Fi paths fall back to direct CoreWLAN (which produces redacted scan results until the user installs the helper bundle)

#### Scenario: `DITING_HELPER` env override
- **WHEN** `DITING_HELPER=/Volumes/Builds/diting-tianer.app` is set
- **THEN** `find_helper()` returns that path, ignoring every other location

### Requirement: The helper SHALL fail fast and loud on TCC denial
The helper SHALL exit with code 3 and emit a single line
`bluetooth unauthorized` to stderr when it detects that Bluetooth
permission has been denied (e.g. the user clicked Don't Allow on the
prompt). Python treats exit code 3 as the canonical "permission
denied" signal and surfaces a state-specific UI message rather than
a generic error.

#### Scenario: User clicks Don't Allow on Bluetooth prompt
- **WHEN** the user denies the BLE permission and Python spawns the helper
- **THEN** the helper exits 3 immediately, Python's BLE poller transitions to permission_state="denied", and the BLE panel renders "(BLE permission required)" rather than "scanning..."

### Requirement: The `associate` subcommand SHALL accept the password on stdin, never on argv
The `associate` subcommand SHALL read at most one line from stdin
as the candidate password. Stdin SHALL be closed by the parent
before the helper begins association. The helper SHALL NOT log
the password, write it to stderr, emit it in any JSON payload, or
include it in any `os_log` / `NSLog` call. The password buffer
SHALL be zeroed before subprocess exit. The subcommand SHALL
reject any password supplied as a command-line argument.

#### Scenario: Empty stdin
- **WHEN** Python pipes an empty stdin to `diting-tianer associate --ssid Cafe-Guest`
- **THEN** the helper interprets that as "no caller-supplied password" and proceeds to the Keychain / AppKit-sheet resolution chain

#### Scenario: Password on stdin
- **WHEN** Python pipes `hunter2\n` to `diting-tianer associate --ssid Cafe-Guest`
- **THEN** the helper uses that password directly in the CoreWLAN `associate(toNetwork:password:error:)` call and never echoes it to any output stream

#### Scenario: Password on argv (mis-use)
- **WHEN** anyone runs `diting-tianer associate --ssid Cafe-Guest --password hunter2`
- **THEN** the helper exits 64 with an error message about unsupported flags; no association is attempted

### Requirement: The `associate` subcommand SHALL attempt the saved-credential path before prompting
The helper SHALL resolve a usable password for the target SSID via the following order before showing the AppKit sheet. For open networks (`CWNetwork.supportsSecurity(.none)`) the helper SHALL call `CWInterface.associate(toNetwork:password:nil error:)` without any Keychain interaction. For secured networks the helper SHALL first attempt to read the SSID's password from its own login-keychain entry via `SecItemCopyMatching` against `kSecClass = kSecClassGenericPassword`, `kSecAttrService = "com.chenchaoyi.diting.tianer"`, `kSecAttrAccount = <SSID>`. On a successful read the helper SHALL pass the recovered password explicitly to `CWInterface.associate(toNetwork:password:error:)`. The helper SHALL NOT rely on CoreWLAN's lower layers to silently pull from the System Keychain (empirically that path is reserved for Apple-signed processes with the `com.apple.wifi.system-services` entitlement and returns an authentication error for third-party helpers). The helper SHALL NOT query `kSecAttrService = "AirPort"` (System keychain) — that path is gated by the `authenticate-admin-nonshared` Authorization Services rule which forces an admin-password dialog on every read and does not accept biometric substitution. The helper SHALL prompt the user (via the AppKit sheet defined below) only when the Keychain read returns no data AND no password was piped in on stdin.

#### Scenario: Open network
- **WHEN** the target SSID has security `none`
- **THEN** the helper calls `associate(...password: nil)` and exits 0 with `{"ok": true, "bssid": "...", "keychain_saved": false, "keychain_read": "skipped-open"}`

#### Scenario: Secured network with diting-cached password
- **WHEN** the user previously joined the SSID via diting's sheet and the cached password lives in the login keychain under `kSecAttrService = "com.chenchaoyi.diting.tianer"`
- **THEN** the OS renders a Touch ID / login-password prompt (the access-control gate defined below); on successful gesture the helper recovers the password, calls `associate(...password: <recovered>)`, no sheet is shown, and the helper exits 0 with `{"ok": true, "bssid": "...", "keychain_saved": false, "keychain_read": "diting"}` (no Keychain write because nothing changed)

#### Scenario: Secured network, no cached password, stdin empty
- **WHEN** `SecItemCopyMatching` returns `errSecItemNotFound` AND Python supplied no stdin password
- **THEN** the helper shows the AppKit password sheet and proceeds only after the user submits or cancels; the response carries `keychain_read: "miss"`

#### Scenario: Secured network, user dismisses the Touch ID prompt
- **WHEN** `SecItemCopyMatching` returns `errSecUserCanceled` (user tapped Cancel on the Touch ID dialog or biometric authentication failed and the user dismissed the passcode fallback)
- **THEN** the helper falls through to the AppKit sheet (same path as `errSecItemNotFound`); the response carries `keychain_read: "denied"`. The cached entry remains untouched.

#### Scenario: Secured network, AirPort-service probe is skipped
- **WHEN** the SSID has a password macOS itself saved under `AirPort/<SSID>` in the System keychain (e.g. the user joined this SSID through the menu-bar Wi-Fi panel)
- **THEN** the helper SHALL NOT attempt to read that entry (would force an admin-password dialog every join — confirmed unusable); it treats the lookup as a miss and falls through to its sheet so the user can type once and have the value cached under diting's own service

### Requirement: The `associate` subcommand SHALL render a native AppKit password sheet when prompting
The helper SHALL display a real `NSPanel` whenever it needs to prompt for a password (secured network, no diting-cached entry, no stdin-supplied password). The panel SHALL contain the helper bundle's icon, the prompt text `Enter the password for "<SSID>"`, an `NSSecureTextField`, a "Remember this network" `NSButton` checkbox (default ON), a "Join" default button (Return key), and a "Cancel" button (Esc key). The panel SHALL be made key and brought to the front via `NSApp.activate(ignoringOtherApps: true)`. On Join, the helper SHALL call `CWInterface.associate(toNetwork:password:error:)` with the typed password. On association success with the checkbox ON, the helper SHALL persist the password to the user's login keychain via `SecItemAdd` against `kSecClass = kSecClassGenericPassword`, `kSecAttrService = "com.chenchaoyi.diting.tianer"`, `kSecAttrAccount = <SSID>`, with a `kSecAttrAccessControl` built by `SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, .userPresence, nil)` (see the new ACL requirement below). On `errSecDuplicateItem` the helper SHALL fall back to `SecItemUpdate` against the same query, writing only `kSecValueData` and preserving the existing `kSecAttrAccessControl` from the original add. The helper SHALL NOT write to the System Keychain. The helper SHALL NOT write to `kSecAttrService = "AirPort"` (would conflict with macOS-managed entries). On any Keychain write failure the helper SHALL exit 0 (the join itself worked) with `keychain_saved: false`. Successful writes SHALL set `keychain_saved: true`.

#### Scenario: User joins from the sheet, leaves Remember checked
- **WHEN** the user types the password, leaves "Remember this network" checked, and clicks Join
- **THEN** CoreWLAN associates with the typed password, the helper performs `SecItemAdd` (or `SecItemUpdate` on duplicate) to its login-keychain service namespace with `.userPresence` access control, and exits 0 with `{"ok": true, "bssid": "...", "keychain_saved": true, "keychain_read": "miss"}`

#### Scenario: User joins from the sheet, unchecks Remember
- **WHEN** the user types the password, unchecks "Remember this network", and clicks Join
- **THEN** CoreWLAN associates, the helper SHALL NOT call `SecItemAdd` / `SecItemUpdate`, and the response carries `keychain_saved: false`

#### Scenario: User cancels the sheet
- **WHEN** the user presses Esc / clicks Cancel
- **THEN** the helper exits 6 with `{"error": "user cancelled", "code": "cancelled"}` on stdout; no association attempt is made and no Keychain write occurs

#### Scenario: Wrong password
- **WHEN** the user submits an incorrect password
- **THEN** the helper exits 7 with `{"error": "authentication failed", "code": "auth_failed"}`; the sheet SHALL NOT re-prompt within the same subprocess (Python invokes a fresh helper for retries) and no Keychain write occurs

#### Scenario: Keychain write fails
- **WHEN** the association succeeds but `SecItemAdd` (or the fallback `SecItemUpdate` on duplicate) returns any status other than `errSecSuccess`
- **THEN** the helper SHALL exit 0 (the join itself worked) with `{"ok": true, "bssid": "...", "keychain_saved": false}`; failure SHALL NOT abort the join

#### Scenario: Stale cached password rotates in place
- **WHEN** an SSID's password is rotated on the AP, the helper's cached read returns the stale value, `associate(...password: <stale>)` fails with `auth_failed`, the user re-invokes from the sheet, and `SecItemAdd` returns `errSecDuplicateItem`
- **THEN** the helper SHALL call `SecItemUpdate` with the same query and only `kSecValueData` in the update attributes; the existing `kSecAttrAccessControl` is preserved so the user does NOT re-grant the `.userPresence` ACL

### Requirement: The `associate` subcommand SHALL refuse Enterprise / 802.1X networks without prompting
The helper SHALL exit 5 immediately when the target SSID's `CWNetwork` reports only Enterprise security variants (any of `wpa2Enterprise`, `wpa3Enterprise`, `wpa2WPA3Enterprise`, or other 802.1X-tagged values) and no non-Enterprise alternative. The response SHALL be emitted with `{"error": "<localized hint>", "code": "enterprise_unsupported"}` on stdout. The helper SHALL NOT show the AppKit sheet, SHALL NOT call `associate(...)`, SHALL NOT read from or write to the Keychain, and SHALL NOT pop any system dialog. The hint SHALL tell the user to join from the system Wi-Fi menu once so subsequent joins use the saved credential.

#### Scenario: Enterprise SSID
- **WHEN** the target SSID is `eduroam` and its `CWNetwork` reports `wpa2Enterprise`
- **THEN** the helper exits 5 with the `enterprise_unsupported` code and no association is attempted

#### Scenario: Mixed Personal + Enterprise SSID
- **WHEN** the target SSID supports both `wpa2Personal` and `wpa2Enterprise` (rare but legal)
- **THEN** the helper treats the network as Personal and proceeds with the normal saved-credential resolution path (login-keychain lookup → sheet on miss)

### Requirement: The `associate` subcommand SHALL fail loudly when the SSID is not in scan range
The helper SHALL refuse to attempt association for SSIDs not
present in a fresh CoreWLAN scan, on the assumption that the
Python caller derived the SSID from a stale scan the helper has
no record of. The helper SHALL exit 8 with `{"error": "...",
"code": "ssid_not_found"}`.

#### Scenario: SSID disappeared between scan and join
- **WHEN** Python opens detail on `Plaza-Wi-Fi`, the AP shuts down, the user confirms join 30 s later, and the helper's pre-flight scan no longer sees the SSID
- **THEN** the helper exits 8 with `ssid_not_found` and no associate call is made

### Requirement: The `associate` response SHALL carry a schema integer independent of the `wifi-scan` schema
The `associate` subcommand's JSON response SHALL include
`"schema": <int>` at top level. The integer SHALL be independent
of the `wifi-scan` schema (a bump on one SHALL NOT force a bump
on the other) and SHALL bump only when fields are removed or
renamed.

#### Scenario: Python parses a future associate response with new fields
- **WHEN** Python (older) parses a `schema=1` response that adds a `link_speed_mbps` field in a future helper version
- **THEN** Python ignores the unknown field and reads the known fields normally

### Requirement: Cached Wi-Fi passwords SHALL be stored in the user's login keychain under a diting-owned service with a `.userPresence` access-control flag
The helper SHALL write all cached Wi-Fi passwords to the user's default keychain (the login keychain on every standard macOS install) under `kSecClass = kSecClassGenericPassword`, `kSecAttrService = "com.chenchaoyi.diting.tianer"`, `kSecAttrAccount = <SSID>`. Every `SecItemAdd` SHALL attach a `kSecAttrAccessControl` produced by `SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, .userPresence, nil)`. The `.userPresence` flag resolves to Touch ID, Apple Watch unlock, or the device passcode at runtime — macOS selects the modality based on hardware capabilities and System Settings. The helper SHALL NOT use `.biometryAny` (excludes Macs without a sensor) or `.biometryCurrentSet` (would invalidate the entry when the user adds a new fingerprint). The helper SHALL NOT set `kSecAttrSynchronizable` (no iCloud Keychain sync — Wi-Fi passwords remain on the local Mac). Subsequent reads of the cached entry via `SecItemCopyMatching` trigger the OS-rendered user-presence dialog. The helper SHALL pass `kSecUseOperationPrompt` on every read with a locale-aware reason string sourced from the `LANG` / `LC_ALL` environment (EN: `diting wants to join Wi-Fi "<SSID>"`; ZH: `diting 想要连接 Wi-Fi "<SSID>"`). The cached value's lifetime is tied to the helper's writes (and to the user's Keychain Access.app); the helper SHALL NOT delete entries on its own — including on `errSecUserCanceled` or on `auth_failed`. Stale-password recovery is the user's explicit re-submission via the AppKit sheet, which routes through `SecItemUpdate` per the password-sheet requirement above.

#### Scenario: First successful write attaches `.userPresence`
- **WHEN** the helper writes a freshly-typed password via `SecItemAdd` and the call returns `errSecSuccess`
- **THEN** the entry has `kSecAttrAccessControl` set such that subsequent `SecItemCopyMatching` on this entry will prompt for user presence (Touch ID / passcode) before returning the password material

#### Scenario: Touch ID succeeds, password is recovered
- **WHEN** the helper calls `SecItemCopyMatching` against a `.userPresence`-protected entry and the user authenticates via Touch ID
- **THEN** the call returns `errSecSuccess` with the password Data and the helper proceeds to `associate(toNetwork:password:error:)` silently

#### Scenario: Mac without Touch ID hardware
- **WHEN** the helper calls `SecItemCopyMatching` against a `.userPresence`-protected entry on a Mac mini or similar device without a biometric sensor or paired Apple Watch
- **THEN** macOS renders the login-password (NOT admin-password) prompt; on submission the call returns `errSecSuccess` and the helper proceeds normally

#### Scenario: User cancels the user-presence dialog
- **WHEN** the user taps Cancel on the Touch ID / login-password prompt
- **THEN** `SecItemCopyMatching` returns `errSecUserCanceled`; the helper folds this to a "miss" and falls through to the AppKit sheet — the cached entry SHALL NOT be deleted

#### Scenario: Helper-rebuild cdhash change preserves the ACL
- **WHEN** the contributor rebuilds the helper bundle (`make helper`) which changes the bundle's code-signing hash, then invokes `j` on an SSID with a pre-existing cached entry
- **THEN** the user-presence prompt fires once per read regardless of cdhash (the `.userPresence` ACL is gated on user gesture, not on calling-app identity); the user is NOT forced to re-grant a per-cdhash "Always Allow" the way they would be for ACL-list-protected items

### Requirement: The helper bundle SHALL ship the diting logo as its AppIcon
The helper bundle SHALL include `Contents/Resources/AppIcon.icns` derived from `docs/design/diting-design/assets/logo-mark.svg`. `Info.plist` SHALL declare `CFBundleIconFile=AppIcon`. The icon SHALL be packed by `helper/build.sh` via `iconutil --convert icns` from a checked-in `helper/Resources/AppIcon.iconset/` containing the standard macOS sizes (16/32/64/128/256/512/1024 px at 1x and 2x where applicable). No build-time SVG rasteriser is required; PNG sources live in the repo.

#### Scenario: Bundle has a logo icon in Finder and in TCC prompts
- **WHEN** the user views `~/Library/Application Support/diting/diting-tianer.app` in Finder
- **THEN** the icon shown is the diting logo, not the generic .app placeholder
- **WHEN** macOS surfaces a TCC prompt whose header pulls the bundle icon (Location Services, Notifications)
- **THEN** the prompt thumbnail is the diting logo

#### Scenario: Build produces AppIcon.icns
- **WHEN** a contributor runs `helper/build.sh`
- **THEN** the produced bundle has `Contents/Resources/AppIcon.icns` present
- **AND** the build step does NOT require any tool beyond what macOS ships (`iconutil`, `sips`, etc. — no `librsvg`, no Inkscape)

### Requirement: The helper SHALL request Location, Bluetooth, and Notifications permissions in a sequenced flow at install time
When launched as a GUI app (`open <bundle>`), the helper SHALL request the three TCC permissions in the order Location → Bluetooth → Notifications. Each request SHALL fire only after the previous one's authorization callback resolves to a non-`.notDetermined` state (Allow, Don't Allow, restricted, or denied — any settled state). The user SHALL see at most one macOS TCC prompt on screen at any time during install, on top of the persistent helper status window.

The status window SHALL render three lines (one per permission) and update each line's status text as the corresponding callback resolves. The window SHALL auto-close ~4 seconds after the third permission's state has settled.

The status window SHALL be laid out top-aligned: its content SHALL be pinned to the top of the content view with consistent padding and the window SHALL be sized to fit its content, leaving no large empty region. The window SHALL show, from the top down, the bundle's app icon (the diting logo), a bold title, a secondary-color explanatory paragraph, and one status row per permission. Each status row SHALL carry a leading status glyph whose symbol and color reflect that permission's state — pending (not yet reached), in-progress (awaiting the user's decision, rendered in the diting brand color), granted, or denied/restricted — alongside the permission's status text.

If any permission resolves to denied or restricted, the helper SHALL continue to the next permission rather than aborting the flow, and the status line for the denied permission SHALL include a "open System Settings → Privacy & Security → ..." hint.

#### Scenario: User clicks Allow on all three
- **WHEN** the user runs install.sh and clicks Allow on Location, then Allow on Bluetooth, then Allow on Notifications
- **THEN** macOS shows exactly one prompt at a time, never two simultaneously
- **AND** the status window shows each permission's row turn from in-progress to a granted glyph as it lands, in order Location → Bluetooth → Notifications
- **AND** the window auto-closes ~4 seconds after the third grant

#### Scenario: User denies a permission mid-flow
- **WHEN** the user clicks Don't Allow on Bluetooth
- **THEN** the status window shows the Bluetooth row with a denied glyph and a Settings hint
- **AND** the helper still requests Notifications next (does not abort the flow)
- **AND** the window auto-closes after the Notifications outcome resolves

#### Scenario: Window is legibly laid out
- **WHEN** the helper status window appears
- **THEN** its content is top-aligned with the diting app icon at the top and one status row per permission, each with a leading status glyph
- **AND** there is no large empty region above or below the content

### Requirement: The helper SHALL expose a `notify` subcommand for sending macOS notifications under the bundle's identity
The helper SHALL accept `diting-tianer notify --title <T> --body <B>` and SHALL post a `UNUserNotificationCenter` notification with the given title and body. Because the helper is a bundle with a `CFBundleIdentifier` and an icon, macOS SHALL attach the bundle icon (the diting logo) to the notification thumbnail.

If `UNUserNotificationCenter.requestAuthorization` was not granted prior, the helper SHALL request it once and proceed only if granted; otherwise it SHALL exit silently. The subprocess SHALL exit within 3 seconds regardless of delivery state (best-effort).

#### Scenario: Watchdog fires a notification
- **WHEN** the Python TUI's anomaly watchdog invokes `diting-tianer notify --title diting --body "Latency spike on gateway:..."`
- **THEN** macOS Notification Center shows a notification with title "diting", the watchdog's body text, and the diting-logo icon
- **AND** the helper subprocess exits with code 0 within 3 seconds

#### Scenario: User has revoked Notifications permission
- **WHEN** the user revokes Notifications for the helper in System Settings and the watchdog later invokes `notify`
- **THEN** the helper subprocess exits silently with no error to the caller
- **AND** no notification appears

### Requirement: The helper SHALL expose a `notification-status` probe subcommand

The helper SHALL accept `diting-tianer notification-status`, which SHALL query
`UNUserNotificationCenter.getNotificationSettings` and exit `0` when the bundle's
Notifications authorization is granted (`.authorized` or `.provisional`) and
non-zero otherwise (`.denied` / `.notDetermined` / timeout). It SHALL print no
JSON — it is an exit-code-only probe, mirroring `bluetooth-status` — and SHALL
exit within a few seconds regardless of outcome. This lets the Python side VERIFY
the Notifications grant (not merely request it) so `diting setup` can report a
trustworthy Notifications state.

Because the probe is exit-code-only and adds no field to any JSON response, it
SHALL NOT change the `wifi-scan` or `associate` schema integers. The subcommand
SHALL appear in the helper's `--help` output so the Python side can detect
whether a given (possibly older) helper supports it and degrade gracefully when
it does not.

#### Scenario: Notifications granted
- **WHEN** the bundle has been granted Notifications and `diting-tianer notification-status` runs
- **THEN** it exits 0 with no stdout JSON

#### Scenario: Notifications not granted
- **WHEN** the bundle's Notifications grant is denied or not yet determined
- **THEN** `diting-tianer notification-status` exits non-zero

#### Scenario: Older helper without the probe is detectable
- **WHEN** the Python side runs `diting-tianer --help` against a helper that predates this subcommand
- **THEN** `notification-status` is absent from the help text, and the caller treats the Notifications grant as unverifiable rather than denied

### Requirement: The helper SHALL expose read-only `location-status` and `bluetooth-authorization` probes

The helper SHALL accept `diting-tianer location-status` and `diting-tianer
bluetooth-authorization`, each an exit-code-only probe of the bundle's TCC
authorization that NEITHER prompts the user NOR powers the radio.
`location-status` SHALL determine the Location authorization via the
`CLLocationManager` authorization-change CALLBACK (which fires once the manager
registers with the location daemon), NOT a synchronous read of
`CLLocationManager.authorizationStatus` immediately after construction — that
premature read returns a spurious `.notDetermined` before registration completes
and would report an authorized bundle as not-determined. It SHALL exit `0` when
the status is `authorizedWhenInUse` / `authorizedAlways`, non-zero otherwise, and
SHALL NOT call `requestWhenInUseAuthorization` (assigning a delegate triggers the
callback without prompting). A bounded settle timeout SHALL fall back to reading
the property (registered by then). `bluetooth-authorization` SHALL read
`CBManager.authorization` (the class property, not a live central manager) and
exit `0` when it is `allowedAlways`, non-zero otherwise. Neither SHALL surface a
TCC prompt — they are read-only so a verification poll can run without stacking
prompts on the helper GUI's flow.

These SHALL appear in the helper's `--help` so the Python side can detect support
and degrade gracefully on an older helper. They print no JSON and SHALL NOT
change the `wifi-scan` or `associate` schema integers. The existing `scan` and
`bluetooth-status` subcommands — the FUNCTIONAL checks (unredacted scan;
`.poweredOn`) used by the TUI and BLE readiness — are unchanged.

#### Scenario: Location authorized is reported reliably (no registration-lag false negative)
- **WHEN** the bundle has Location granted and `diting-tianer location-status` runs as a fresh process
- **THEN** it exits 0 (via the authorization callback once registration completes), with no macOS prompt surfaced and no scan performed — it does NOT return notDetermined due to reading the property before the manager registered

#### Scenario: Bluetooth not yet authorized
- **WHEN** the bundle's Bluetooth grant is not determined and `diting-tianer bluetooth-authorization` runs
- **THEN** it exits non-zero, with no macOS Bluetooth prompt surfaced

#### Scenario: Older helper without the probes is detectable
- **WHEN** the Python side runs `diting-tianer --help` against a helper that predates these subcommands
- **THEN** `location-status` / `bluetooth-authorization` are absent from the help text, and the caller falls back to the functional probes

### Requirement: Launching the bundle with Cocoa flags SHALL launch the GUI, not error

The helper SHALL treat only its documented tokens as subcommands (`scan`,
`ble-scan`, `bluetooth-status`, `location-status`, `bluetooth-authorization`,
`notification-status`, `notify`, `associate`, `--help` / `-h`). When the bundle
is launched with a first argument that is NOT a known subcommand but IS a flag
(begins with `-`), the helper SHALL launch its GUI permission window rather than
treat it as an unknown subcommand. This is required because `diting setup` and
the installer open the bundle with `open … --args -AppleLanguages "(<tag>)"` (to
localise the macOS TCC prompts), which injects `-AppleLanguages` as the first
argument; the GUI is the only path that requests the Location / Bluetooth /
Notifications prompts, so it MUST launch on that path. A first argument that is
neither a known subcommand nor a flag (a genuine typo) SHALL still exit non-zero
with an "unknown subcommand" message.

#### Scenario: Opened with -AppleLanguages launches the prompt window
- **WHEN** the bundle is opened with `open --env DITING_LANG=en <bundle> --args -AppleLanguages "(en)"`
- **THEN** the helper launches its GUI and requests the macOS permission prompts (it does NOT exit on an "unknown subcommand")

#### Scenario: A real typo still errors
- **WHEN** the helper is run as `diting-tianer frobnicate`
- **THEN** it prints "unknown subcommand frobnicate" and exits non-zero

#### Scenario: Known subcommands are unaffected
- **WHEN** the helper is run as `diting-tianer location-status`
- **THEN** it runs the read-only Location probe and exits with its status code, with no GUI

### Requirement: The `scan` subcommand SHALL NOT prompt for Location Services

The `scan` subcommand SHALL NOT trigger a Location Services TCC prompt. It SHALL
register as a CoreLocation consumer by assigning a `CLLocationManager` delegate —
which delivers the bundle's settled authorization via the authorization callback
WITHOUT prompting — and SHALL run the (unredacted) CoreWLAN scan only once the
authorization has settled to authorized. For a `notDetermined` (grant pending),
`denied`, or `restricted` status it SHALL emit a redacted scan and SHALL NOT call
`requestWhenInUseAuthorization`. Because `scan` runs on every poll tick, prompting
from it re-popped the Location dialog on every tick while the grant was
`notDetermined`; surfacing the Location prompt is the GUI helper's job (a single
dialog driven by the install / `diting setup` / auto-launch flow), never the
scan's.

#### Scenario: Repeated scans on an ungranted bundle do not prompt
- **WHEN** the bundle's Location authorization is `notDetermined` and `scan` is invoked repeatedly (e.g. once per poll tick during an audit)
- **THEN** no Location prompt appears; each invocation returns a redacted scan

#### Scenario: Authorized bundle still scans unredacted
- **WHEN** the bundle has been granted Location Services
- **THEN** `scan` registers the CoreLocation consumer and returns unredacted SSID / BSSID rows as before

### Requirement: The helper SHALL expose a `camsnap` subcommand that captures one JPEG frame
The helper bundle SHALL expose a `camsnap` subcommand that opens the default
video capture device, grabs a single still frame, encodes it as JPEG, and prints
a schema-versioned JSON object to stdout carrying the format, pixel width and
height, and the base64 image bytes. It SHALL accept optional parameters for
target dimensions and JPEG quality. On camera TCC denial it SHALL fail fast with
the helper's denial exit code (3), never emitting a partial or fake frame. The
subcommand SHALL live on the existing `diting-tianer` bundle so it inherits that
bundle's cdhash and single TCC subject, rather than shipping a second bundle.

#### Scenario: One-shot frame to stdout
- **WHEN** `camsnap` is invoked and camera access is authorized
- **THEN** it prints one JSON object with `schema`, `fmt`, width, height, and base64 JPEG bytes, then exits 0

#### Scenario: Camera denied fails loud
- **WHEN** `camsnap` is invoked and camera access is denied or restricted
- **THEN** it exits with code 3 and emits no image bytes

#### Scenario: camsnap response carries its own schema integer
- **WHEN** the `camsnap` JSON output is parsed
- **THEN** it carries a `schema` integer independent of the `wifi-scan` and `associate` schemas, versioned additively

### Requirement: The helper SHALL expose a `camstream` subcommand for warmed-up continuous frames
The helper bundle SHALL expose a `camstream` subcommand that opens the default video capture device once, warms up auto-exposure, and emits newline-delimited schema-versioned JPEG JSON frames to stdout until terminated, avoiding per-frame cold-start latency and underexposed first frames.

#### Scenario: Continuous warmed-up stream to stdout
- **WHEN** `camstream` is invoked and camera access is authorized
- **THEN** it opens the camera once, warms up auto-exposure, emits newline-delimited JPEG JSON frames carrying `schema`, `fmt`, width, height, and base64 JPEG bytes, and exits cleanly on termination

#### Scenario: Bundle declares camera usage description
- **WHEN** the helper bundle is built with `NSCameraUsageDescription` in `Info.plist`
- **THEN** macOS can prompt for Camera TCC access during foreground `diting companion camera on` or TUI camera enablement, and any prior bundle cdhash invalidation is recovered via `diting setup`

### Requirement: Helper launches SHALL isolate instances with `open -n`, pin ARC roots, report strongest security, and decode Eddystone-EID `0x30`
`diting-tianer` SHALL pass `-n` to `/usr/bin/open` in both `scan` and `notify` launch wrappers so concurrent invocations do not collide with an existing bundle instance, retain long-lived `BLEScanner` / `AVCaptureSession` / `CamStreamer` instances in file-scoped roots before `dispatchMain()`, evaluate `sampleSecurity` from strongest cipher (`wpa3Enterprise`/`wpa3Personal`) to weakest (`none`) so WPA2/WPA3 transitional APs report WPA3, and recognize Eddystone-EID via frame byte `0x30`.

#### Scenario: Transitional WPA2/WPA3 network reports WPA3
- **WHEN** `sampleSecurity` inspects a `CWNetwork` supporting both `wpa2Personal` and `wpa3Personal`
- **THEN** it returns `wpa3Personal` rather than `wpa2Personal`

### Requirement: Helper Wi-Fi payloads SHALL surface current association identity (`ssid`, `bssid`, `channel`) and expose a lightweight `connection` subcommand

The Swift helper (`diting-tianer`) SHALL include optional `ssid`, `bssid`, and `channel` fields in the `interface` object of `scan` responses when associated and authorized, and SHALL expose a `connection` subcommand that returns the current interface metadata without running a full network scan.

#### Scenario: `scan` includes current association identity when authorized
- **WHEN** `diting-tianer scan` runs with Location Services granted and Wi-Fi is associated
- **THEN** the response's `interface` object includes `ssid`, `bssid`, and `channel` alongside `name`, `country_code`, and `hardware_address`

#### Scenario: `connection` returns current association identity without scanning
- **WHEN** `diting-tianer connection` runs with Location Services granted
- **THEN** it exits 0 and prints a JSON object containing `schema` and `interface` (`name`, `ssid`, `bssid`, `channel`, `country_code`, `hardware_address`) without calling `scanForNetworks`

### Requirement: LaunchServices helper wrappers propagate inner error exit codes and JSON errors
When `diting-tianer` launches inner `associate`, `scan`, or `connection` workers via `/usr/bin/open -W`, the outer wrapper SHALL inspect the inner JSON payload and exit non-zero whenever an error occurred, and `_helper.py` SHALL inspect JSON `code`/`error` fields so `associate` error codes and scan failures are never masked by `open`'s exit status `0`.

#### Scenario: Associate auth_failed propagates even when outer exit is 0
- **WHEN** `diting-tianer associate` emits `{"ok": false, "code": "auth_failed", "error": "wrong password"}`
- **THEN** `_helper.associate()` returns `AssociateResult(ok=False, error_code="auth_failed", error_message="wrong password")`

### Requirement: Helper invocations SHALL clean up process groups and temporary files on timeout and localize camera prompts
Python helper invocations (`scan_with_error()`, `connection_identity()`, and `associate()`) SHALL run in a dedicated POSIX process group (`start_new_session=True`) and, on timeout, send `SIGTERM` followed by a bounded grace window before escalating to `SIGKILL`. `associate()` SHALL propagate `DITING_LANG` matching the active `i18n` locale. The Swift helper's LaunchServices outer wrappers (`WiFiScan.swift`, `WiFiAssociate.swift`) SHALL trap `SIGTERM` to terminate `/usr/bin/open` and unlink staged temporary files (`diting-scan-*`, `diting-conn-*`, `diting-assoc-*`), and SHALL opportunistically sweep stale temporary files older than 5 minutes. Both `helper/Resources/en.lproj/InfoPlist.strings` and `helper/Resources/zh-Hans.lproj/InfoPlist.strings` SHALL define `NSCameraUsageDescription`.

#### Scenario: Helper timeout sends SIGTERM before SIGKILL and cleans up
- **WHEN** a helper `scan`, `connection`, or `associate` subprocess exceeds its timeout
- **THEN** `_run_helper_subprocess()` delivers `SIGTERM` to the process group before escalating to `SIGKILL`
- **AND** the Swift outer wrapper removes its temp handoff files on `SIGTERM`

#### Scenario: Helper localization covers NSCameraUsageDescription and associate locale
- **WHEN** `diting` runs with `--lang zh` and invokes `_helper.associate()`
- **THEN** `DITING_LANG=zh` is forwarded in the subprocess environment
- **AND** both `en.lproj/InfoPlist.strings` and `zh-Hans.lproj/InfoPlist.strings` define `NSCameraUsageDescription`

### Requirement: Swift helper SHALL harden camera capture, signal-safe disclaim, build atomicity, and CLI argument validation
`CameraCommands.swift` SHALL select the highest supported `AVCaptureSession.Preset` via `canSetSessionPreset` after adding the video input, observe session runtime errors and camera disconnects plus a first-frame stall watchdog in `camstream`, support single-axis `--width`/`--height` downscaling, and use monotonic `ProcessInfo.processInfo.systemUptime` for warmup and throttling. `Disclaim.swift` SHALL mask `SIGTERM`/`SIGINT`/`SIGHUP` across `posix_spawn` (restoring an empty mask in the child), resolve the executable path via `Bundle.main.executablePath`, exit non-zero on `waitpid` failure, and honor non-empty regional `DITING_LANG` prefixes (`zh-Hans`). `BLEScan.swift` SHALL cancel `connectedTimer` on `.resetting` and restart; `StatusAndNotify.swift` SHALL validate `DITING_LOC_SETTLE` is finite and non-negative; `AppDelegate.swift` SHALL stop location updates after settling, handle globally disabled Location Services, map `.poweredOff` to `.denied`, and refit window height; `main.swift` SHALL exit 64 on unknown `--flags` rather than launching the GUI; and `helper/build.sh` SHALL force relink when `Info.plist` is newer than the binary and assemble/sign in a staging directory before atomically replacing `diting-tianer.app`.

#### Scenario: Unknown CLI flags exit 64 instead of launching the GUI
- **WHEN** `diting-tianer --unknown-flag` is invoked
- **THEN** the helper writes an error to stderr and exits 64 without starting `NSApplication.shared.run()`

#### Scenario: Info.plist edit forces Swift relink and atomic bundle swap
- **WHEN** `helper/build.sh` runs after `Info.plist` is modified
- **THEN** the stale release binary is removed prior to `swift build` and the bundle is assembled and signed in a staging path before replacing `diting-tianer.app`

### Requirement: Unified diting.app bundle SHALL provide Menu Bar UI, TCC onboarding, and headless CLI subcommands
The Swift bundle under `helper/` SHALL build `diting.app` (`CFBundleIdentifier`
`dev.ccy.diting.desktop`, executable `diting-app`, `LSUIElement=true`), retiring
`diting-tianer` user-facing naming while `_helper.find_helper()` retains
fallback discovery for legacy `diting-tianer.app` installations. Short-lived CLI
subcommands (`scan`, `connection`, `ble-scan`, `camsnap`, `camstream`, status
probes, `notify`, `associate`) SHALL execute and exit without single-instance
blocking. Launching `diting.app` without a CLI subcommand SHALL run a
single-instance `NSStatusItem` Menu Bar controller reading
`~/.diting/daemon-status.json` on menu open, and SHALL present the TCC
permission onboarding window when `--setup` is passed or required TCC grants are
`notDetermined`.

#### Scenario: find_helper prefers diting.app and falls back to legacy diting-tianer.app
- **WHEN** `diting.app` exists alongside or instead of `diting-tianer.app`
- **THEN** `_helper.find_helper()` resolves `diting.app/Contents/MacOS/diting-app`, and falls back to `diting-tianer.app/Contents/MacOS/diting-tianer` only when `diting.app` is absent

### Requirement: Unified diting.app Menu Bar and TCC onboarding window SHALL support repeated setup opens and truthful stopped-daemon state
`HelperAppDelegate.presentOnboardingWindow()` SHALL advance cleanly through Location, Bluetooth, and Notifications on repeated opens within a long-lived `diting.app` Menu Bar process (guarding its auto-close timer by window generation), `MenuBarController` SHALL suppress stale radio/inventory rows when `diting daemon` is stopped and read pairing/camera toggles directly from `diting-companion.json`, and TUI startup permission recovery SHALL invoke `diting.app` with `-n --args --setup` so an active Menu Bar process still presents the onboarding window.

#### Scenario: Re-opening Permissions Setup from Menu Bar advances past settled Location TCC
- **WHEN** the user opens "Permissions Setup…" in `diting.app` a second time after Location authorization is already settled
- **THEN** the onboarding window immediately advances through Bluetooth and Notifications without hanging at Step `1/3`

### Requirement: Menu Bar mode SHALL present a structured SwiftUI popover, Retina-scaled brand status item, and native QR pairing
When launched in resident Menu Bar mode (no CLI subcommand and no `--setup` flag), `diting.app` SHALL register an `NSStatusItem` with `autosaveName = "diting.statusItem"` and render the canonical `assets/logo-mark.svg` pixel-art beast at `2.5 pt` per 8-unit cell (`22.5×16.25 pt` within a `25×18 pt` status-bar canvas) plus a live semantic health indicator dot when `diting daemon` is running. Left-clicking the status item SHALL toggle a non-animated (`animates = false`) SwiftUI `NSPopover` organized into Header, Live Connection & Radio KPIs, 7-Day Stability & Newcomer Insights, Mobile Companion Native Pairing, and Pinned Footer zones; right-clicking (or Control-clicking) SHALL open a compact context menu including Quit. Inside the Mobile Companion zone, the user SHALL be able to generate or rotate a pairing channel (`diting companion pair --json`), render the `diting-pair://` URI as a crisp nearest-neighbor QR image via `CIQRCodeGenerator`, probe Relay `/healthz` reachability, copy the pairing URI to the clipboard, toggle Remote Camera, and unpair without launching `Terminal.app`.

#### Scenario: Left-click opens structured popover and right-click opens context menu
- **WHEN** `diting.app` is running as the sole Menu Bar instance (`menubar.lock` held)
- **THEN** left-clicking the status item toggles the SwiftUI `NSPopover` without Dock flash, and right-clicking presents the compact context menu with `Quit diting`

#### Scenario: Native QR pairing inside Menu Bar without Terminal
- **WHEN** the user clicks `Pair Phone` (or `Rotate Code`) in the Menu Bar popover
- **THEN** `diting.app` invokes `diting companion pair --json`, displays the crisp `CIQRCodeGenerator` QR image and copyable `diting-pair://` URI inline, probes `<relay_url>/healthz`, and updates pairing status live while the running daemon hot-reloads the new channel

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

### Requirement: Menu Bar SHALL execute CLI tasks concurrently with dual-pipe draining, cancelable Checkup, and flock liveness
`MenuBarController` SHALL execute `diting` CLI commands on a concurrent background queue while draining `stdout` and `stderr` pipes concurrently via `DispatchGroup` under a bounded watchdog timeout (`35s` default), allow cancelling an in-progress inline Checkup (`Cancel` / `xmark`) by terminating the subprocess and restoring `.transient` popover behavior, verify daemon liveness via non-blocking `flock(LOCK_EX | LOCK_NB)` on `daemon.flock` (falling back to `kill(pid, 0)` only when `daemon.flock` is absent), and create watched state/config directories with `0o700` permissions.

#### Scenario: Cancelling an in-progress inline Checkup
- **WHEN** an inline Checkup subprocess is running and the operator clicks `Cancel` or `xmark`
- **THEN** `MenuBarController` terminates the active Checkup subprocess, clears `checkupRunning`, and restores `popover.behavior = .transient`

#### Scenario: Orphaned daemon.lock with recycled PID does not report running
- **WHEN** `daemon.lock` contains a live non-daemon PID while `daemon.flock` exists on disk and is unlocked
- **THEN** `readLiveMenuSnapshot` probes `daemon.flock`, detects that no process holds the exclusive lock, and reports `daemonRunning == false`

### Requirement: Menu Bar popover SHALL render honest pre-history state, lingering newcomers, localized checkup reasons, and bounded scroll findings
When `MenuSnapshot.weekly` is `nil`, `MenuBarPopoverView` SHALL render calm parenthesised italic empty-state copy rather than a fabricated `100/100 [A]` score. When `weekly.topUnconfirmed` is non-empty, the 7-day section SHALL preview the top 1–2 lingering unconfirmed devices. The header status capsule dot SHALL share `dotStateForSnapshot` state colors, structured English `diting checkup --json` finding reasons and CLI error fallbacks SHALL localize into Chinese when `zh == true`, and the checkup findings list SHALL cap its vertical height inside a `220 pt` `ScrollView` so small displays never clip the footer.

#### Scenario: Popover renders with nil weekly history and multi-finding Chinese checkup
- **WHEN** `MenuBarPopoverView` renders in Chinese with `snapshot.weekly == nil` and 15 checkup findings
- **THEN** the 7-day section shows parenthesised italic empty copy without `100/100`, finding reasons render in Chinese, and the findings container caps height via `ScrollView` keeping the footer visible

### Requirement: Login Auto-start SHALL manage a companion Aqua LaunchAgent for the Menu Bar app without terminating live interactive sessions
Enabling login auto-start (`diting daemon install` or Menu Bar `Auto-start: On`) SHALL write and bootstrap `~/Library/LaunchAgents/dev.ccy.diting.daemon.plist` AND write a companion Aqua LaunchAgent `~/Library/LaunchAgents/dev.ccy.diting.menubar.plist` (`Label: "dev.ccy.diting.menubar"`, `RunAtLoad: true`, `KeepAlive: false`, `LimitLoadToSessionType: "Aqua"`, launching `<diting.app>/Contents/MacOS/diting-app --menubar`), launching the Menu Bar bundle if no live `menubar.lock` holder is already running. Disabling login auto-start interactively (`diting daemon uninstall` or Menu Bar `Auto-start: Off`) SHALL boot out `dev.ccy.diting.daemon` and remove both LaunchAgent plist files without sending `SIGTERM` to an interactive Menu Bar process currently open under the user's cursor, while package uninstall (`Homebrew Cask` `uninstall launchctl` / `zap`) SHALL remove both `dev.ccy.diting.daemon` and `dev.ccy.diting.menubar`.

#### Scenario: Mac reboot with Auto-start enabled launches both headless daemon and Menu Bar icon
- **WHEN** `diting daemon install` has been executed and macOS reboots into a user Aqua login session
- **THEN** both `dev.ccy.diting.daemon.plist` and `dev.ccy.diting.menubar.plist` have `RunAtLoad: true`, restoring both `diting daemon run` and `diting.app --menubar` automatically

#### Scenario: Toggling Auto-start Off inside the Menu Bar keeps the current Menu Bar window alive
- **WHEN** the user clicks `Auto-start: On` inside `diting.app` to disable login auto-start
- **THEN** `dev.ccy.diting.daemon.plist` and `dev.ccy.diting.menubar.plist` are removed so neither starts on next login, while the currently open `diting.app` Menu Bar process continues running until the user explicitly chooses Quit

### Requirement: Menu Bar status indicator SHALL scope unconfirmed-LAN warnings to home networks and surface terminal launcher errors inline
The Menu Bar status-bar dot SHALL NOT enter `.warning` solely due to `unconfirmed_lan_count > 0` when the active scene is `office` or `public`. Report Markdown copy actions SHALL debounce concurrent clicks, checkup Markdown export SHALL label `"low"` confidence findings as `LOW` / `提示` while rendering corroborating finding reasons in popover cards, and `launchInTerminal` SHALL sweep stale `launch-*.command` scripts and surface an inline error notice if the `diting` CLI binary cannot be resolved.

#### Scenario: Office scene with unconfirmed colleague LAN hosts keeps a healthy status-bar dot
- **WHEN** the active daemon snapshot reports `scene == "office"`, `weekly_summary.score == 92`, and `unconfirmed_lan_count == 34`
- **THEN** `dotStateForSnapshot` returns `.runningHealthy` rather than `.warning`

### Requirement: Menu Bar popover SHALL provide interactive drill-down drawers, actionable remediation guidance, and paired peer identity
`diting.app` Menu Bar SHALL use a single-active-drawer accordion (`408 pt` width) providing: (1) an inline **Device Review** drawer reachable from the unconfirmed badge and preview rows with To-Do guidance and one-click `Confirm`, `Flag`, and `Confirm Online` actions; (2) an inline **History** drawer reachable from the footer `History` button and the clickable `Outages N` summary row supporting category filters (`All`, `Outages`, `Network`, `Devices`, `Security`), `24h`/`7d` window toggle, search, expandable technical detail, and Markdown copy; (3) **Actionable Checkup** finding cards surfacing structured UPnP port-forwarding rules, per-plane `Next Steps` (`To-Do`) remediation checklists, and RFC1918-validated `Open Router Admin` / device-trust actions while fusing fresh `< 30s` live daemon LAN/BLE inventory; (4) **Paired Companion Peer Identity** distinguishing `Awaiting phone scan` from active paired phone models/versions; and (5) explicit `Copy 7d Report` labeling and daily bar tooltips.

#### Scenario: Drilling into UPnP gateway findings and unconfirmed devices in Menu Bar
- **WHEN** a user opens `diting.app` Menu Bar with unconfirmed LAN devices and a UPnP port-forwarding checkup finding
- **THEN** clicking the unconfirmed pill opens the Device Review drawer with one-click Confirm/Flag actions, and the UPnP finding renders individual forwarded rules alongside localized Next Steps remediation items and an RFC1918 router admin action

### Requirement: Menu Bar popover SHALL render a monochrome-first hierarchy with plain-language verdict, next steps, and inline alert controls
`diting.app` Menu Bar SHALL render healthy metrics in neutral monochrome typography without ALL-CAPS chrome or process/channel plumbing, present a plain-language network verdict with actionable next-step guidance, offer one-click Home Baseline onboarding and inline Alert Controls, and toggle login auto-start without terminating an active daemon.

#### Scenario: Healthy home network renders calm verdict and non-destructive login toggle
- **WHEN** `diting.app` Menu Bar renders an associated healthy home Wi-Fi snapshot and the user toggles `Launch at login` off
- **THEN** the popover displays a plain-language healthy verdict with monochrome metrics, inline Alert Controls, and removes the login LaunchAgent plist while keeping the active daemon running
