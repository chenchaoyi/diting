// TCC permission probes and UserNotification dispatch.

import Cocoa
import CoreBluetooth
import CoreLocation
import Foundation
import UserNotifications

private var g_bluetoothProbe: BluetoothStatusProbe?

/// Lightweight Bluetooth-permission probe used by the Python launcher
/// to decide whether to prompt the user before starting the TUI. We
/// initialise CBCentralManager and wait for the first state change,
/// then exit with a code that maps directly to a permission outcome.
/// The 2 s timeout exists because TCC silently leaves
/// `central.state == .unknown` forever when permission was never asked
/// — a non-event we still need to translate into an exit code.
final class BluetoothStatusProbe: NSObject, CBCentralManagerDelegate {
    private var manager: CBCentralManager!

    func start() {
        manager = CBCentralManager(delegate: self, queue: nil)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            exit(0)
        case .unauthorized:
            exit(3)
        case .poweredOff:
            exit(4)
        case .unsupported:
            exit(5)
        case .resetting, .unknown:
            // Wait for the next state update or for the timeout.
            return
        @unknown default:
            exit(2)
        }
    }
}

func runBluetoothStatusProbe() -> Never {
    // Same disclaim hop as the live ble-scan path so TCC checks against
    // our own bundle's Info.plist instead of the launching terminal's.
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    let probe = BluetoothStatusProbe()
    g_bluetoothProbe = probe
    probe.start()
    DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) {
        // No state update arrived in time. Could be silent TCC denial
        // or a transient OS hiccup; both are "not granted" from the
        // launcher's point of view.
        exit(2)
    }
    dispatchMain()
}

// ---------------------------------------------------------------------
// `notification-status` subcommand
//
// Exit-code-only probe of the bundle's Notifications TCC authorization,
// mirroring `bluetooth-status`. Lets the Python side VERIFY the
// Notifications grant (not just request it) so `diting setup` can report
// a trustworthy state. `getNotificationSettings` is a read — it never
// prompts. We take the same disclaim hop as the other probes so the
// authorization is attributed to OUR bundle, not the launching terminal.
//
//   exit 0  .authorized / .provisional  (granted)
//   exit 3  .denied
//   exit 4  .notDetermined
//   exit 2  timeout / unknown
func runNotificationStatusProbe() -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    // Read-only query; prohibit any Dock-icon flash just like `notify`.
    NSApplication.shared.setActivationPolicy(.prohibited)
    let center = UNUserNotificationCenter.current()
    center.getNotificationSettings { settings in
        switch settings.authorizationStatus {
        case .authorized, .provisional:
            exit(0)
        case .denied:
            exit(3)
        case .notDetermined:
            exit(4)
        @unknown default:
            exit(2)
        }
    }
    // No callback in time → treat as not granted from the caller's POV.
    DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) {
        exit(2)
    }
    dispatchMain()
}

// ---------------------------------------------------------------------
// `location-status` / `bluetooth-authorization` subcommands
//
// READ-ONLY TCC authorization probes for `diting setup`'s verification
// poll. Unlike `scan` (which calls requestWhenInUseAuthorization) and
// `bluetooth-status` (which spins up a live CBCentralManager), these read
// the authorization *property* only — they never prompt and never power
// the radio — so a poll can verify state without stacking prompts on top
// of the helper GUI's one-at-a-time grant flow. Same disclaim hop as the
// other probes so TCC attributes to OUR bundle.
//
//   exit 0 authorized · 3 denied · 4 notDetermined · 5 restricted · 2 unknown
//
// Location is read via the delegate callback, NOT a synchronous property
// read: a freshly-created `CLLocationManager` reports `.notDetermined`
// until it registers with the location daemon (which takes a moment), so
// reading `.authorizationStatus` immediately in a short-lived process
// returns a spurious `.notDetermined` even when the bundle is actually
// authorized — which left `diting setup` stuck on "Location: waiting"
// forever. `locationManagerDidChangeAuthorization` fires once registration
// completes with the REAL status, and assigning a delegate triggers it
// WITHOUT calling `requestWhenInUseAuthorization` (so still no prompt).
private func exitForLocation(_ status: CLAuthorizationStatus) -> Never {
    switch status {
    case .authorizedAlways, .authorizedWhenInUse: exit(0)
    case .denied: exit(3)
    case .notDetermined: exit(4)
    case .restricted: exit(5)
    @unknown default: exit(2)
    }
}

final class LocationStatusProbe: NSObject, CLLocationManagerDelegate {
    let manager = CLLocationManager()
    func start() { manager.delegate = self }
    // Modern (macOS 11+) callback. A first `.notDetermined` may precede the
    // settled status, so we wait through it; the caller's timeout reads the
    // property directly if nothing settles.
    func locationManagerDidChangeAuthorization(_ m: CLLocationManager) {
        if m.authorizationStatus != .notDetermined { exitForLocation(m.authorizationStatus) }
    }
    // Pre-11 spelling.
    func locationManager(_ m: CLLocationManager, didChangeAuthorization status: CLAuthorizationStatus) {
        if status != .notDetermined { exitForLocation(status) }
    }
}

func runLocationStatusProbe() -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    let probe = LocationStatusProbe()
    probe.start()
    // Settle timeout: the callback didn't deliver a non-notDetermined
    // status, so the grant really is pending (or denied/restricted) — read
    // the now-registered property directly. The bound defaults to 4 s (long
    // enough for daemon registration on an actually-granted system), but
    // `diting setup`'s prompt-launch pre-check sets DITING_LOC_SETTLE to a
    // shorter value so a not-yet-granted system is reported quickly and the
    // permission window is not held back by this read.
    let settle = ProcessInfo.processInfo.environment["DITING_LOC_SETTLE"]
        .flatMap(Double.init)
        .flatMap { $0.isFinite && $0 >= 0 ? min($0, 30.0) : nil } ?? 4.0
    DispatchQueue.main.asyncAfter(deadline: .now() + settle) {
        exitForLocation(probe.manager.authorizationStatus)
    }
    dispatchMain()
}

func runBluetoothAuthorizationProbe() -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    switch CBManager.authorization {
    case .allowedAlways:
        exit(0)
    case .denied:
        exit(3)
    case .notDetermined:
        exit(4)
    case .restricted:
        exit(5)
    @unknown default:
        exit(2)
    }
}

// ---------------------------------------------------------------------
// `notify` subcommand
//
// Posts a single UserNotification under the bundle's identity so the
// notification carries the helper's app icon (the diting logo) instead
// of /usr/bin/osascript's AppleScript scroll. The Python TUI's anomaly
// watchdog (_watchdog.py) shells out to this rather than emitting via
// osascript.
//
// Same outer / inner LaunchServices split as `scan`. The reason is the
// same macOS 26 TCC asymmetry: direct-exec subprocesses of an ad-hoc-
// signed bundle's binary do NOT inherit the bundle's TCC grants. For
// Notifications that means `requestAuthorization` reports `granted=false`
// even when the user clicked Allow during the install-time HelperAppDelegate
// flow. The fix mirrors `runScanAndDumpJSON`:
//
//   A. Outer (no DITING_NOTIFY_VIA_LAUNCH env): spawn ourselves via
//      `/usr/bin/open -W -g -a <bundle>` so the inner instance is
//      LaunchServices-attributed and sees the bundle's Notifications
//      grant. Title + body travel via env vars (newline / quote safe).
//   B. Inner (DITING_NOTIFY_VIA_LAUNCH=1): set activation policy to
//      `.prohibited` (defence-in-depth alongside LSUIElement=true so
//      nothing can ever flash even on older macOS), call
//      UNUserNotificationCenter, exit.
//
// We wait briefly before exit() in the inner half so the notification
// request actually makes it through the system daemon — a process
// that exits too fast can lose the message. 1 s is enough in practice.
// ---------------------------------------------------------------------

func runNotifyAndExit(args: [String]) -> Never {
    if ProcessInfo.processInfo.environment["DITING_NOTIFY_VIA_LAUNCH"] == "1" {
        runNotifyViaLaunchInner()
    }
    runNotifyViaLaunchOuter(args: args)
}

/// Safely decode `--user-info <json>` into string key/value pairs for `UNMutableNotificationContent`.
func decodeNotifyUserInfo(_ rawJSON: String) -> [String: String] {
    let trimmed = rawJSON.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty,
          let data = trimmed.data(using: .utf8),
          let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
        return [:]
    }
    var out: [String: String] = [:]
    for (k, v) in obj {
        let key = k.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { continue }
        if let s = v as? String {
            out[key] = s
        } else if let b = v as? Bool {
            out[key] = b ? "true" : "false"
        } else if let n = v as? NSNumber {
            out[key] = n.stringValue
        }
    }
    return out
}

/// Parse `--title T [--subtitle S] --body B [--id ID] [--user-info JSON]` out of an arg list.
/// Used by the outer half to thread the values through env vars to the inner half.
func parseNotifyArgs(_ args: [String]) -> (
    title: String,
    subtitle: String,
    body: String,
    identifier: String,
    userInfoJSON: String
) {
    var title = ""
    var subtitle = ""
    var body = ""
    var identifier = ""
    var userInfoJSON = ""
    var i = 0
    while i < args.count {
        let arg = args[i]
        if arg == "--title" && i + 1 < args.count {
            title = args[i + 1]
            i += 2
        } else if arg == "--subtitle" && i + 1 < args.count {
            subtitle = args[i + 1]
            i += 2
        } else if arg == "--body" && i + 1 < args.count {
            body = args[i + 1]
            i += 2
        } else if (arg == "--id" || arg == "--identifier") && i + 1 < args.count {
            identifier = args[i + 1]
            i += 2
        } else if arg == "--user-info" && i + 1 < args.count {
            userInfoJSON = args[i + 1]
            i += 2
        } else {
            i += 1
        }
    }
    return (title, subtitle, body, identifier, userInfoJSON)
}

/// Derive a stable notification collapse identifier when `--id` is omitted so
/// repeated warnings of the same category replace rather than stacking banners.
func collapseIdentifierForNotification(title: String, body: String, explicit: String = "") -> String {
    let clean = explicit.trimmingCharacters(in: .whitespacesAndNewlines)
    if !clean.isEmpty {
        return clean
    }
    let text = "\(title) \(body)".lowercased()
    if text.contains("evil") || text.contains("arp") || text.contains("spoof")
        || text.contains("tracker") || text.contains("钓鱼") || text.contains("欺骗")
        || text.contains("追踪") || text.contains("风险") {
        return "diting.alert.security"
    }
    if text.contains("disassociated") || text.contains("outage") || text.contains("loss")
        || text.contains("断开") || text.contains("断网") || text.contains("丢包") {
        return "diting.alert.connectivity"
    }
    if text.contains("device") || text.contains("host") || text.contains("设备") || text.contains("终端") {
        return "diting.alert.devices"
    }
    return "diting.alert.general"
}

/// Outer half: spawn the bundle via `open` so the inner half runs
/// LaunchServices-attributed (and thus sees the bundle's Notifications
/// authorization). Returns the inner's exit code.
private func runNotifyViaLaunchOuter(args: [String]) -> Never {
    let (title, subtitle, body, identifier, userInfoJSON) = parseNotifyArgs(args)
    if title.isEmpty && body.isEmpty {
        FileHandle.standardError.write(
            "notify: --title and/or --body required\n".data(using: .utf8)!
        )
        exit(64)
    }

    let bundlePath = Bundle.main.bundlePath
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    var openArgs = [
        "-W",                                       // wait for app to exit
        "-g",                                       // do not bring to front
        "-n",                                       // isolate from concurrent bundle instances
        "-a", bundlePath,                           // target bundle
        "--env", "DITING_NOTIFY_VIA_LAUNCH=1",
        "--env", "DITING_NOTIFY_TITLE=\(title)",
        "--env", "DITING_NOTIFY_BODY=\(body)",
    ]
    if !subtitle.isEmpty {
        openArgs += ["--env", "DITING_NOTIFY_SUBTITLE=\(subtitle)"]
    }
    if !identifier.isEmpty {
        openArgs += ["--env", "DITING_NOTIFY_ID=\(identifier)"]
    }
    if !userInfoJSON.isEmpty {
        openArgs += ["--env", "DITING_NOTIFY_USER_INFO=\(userInfoJSON)"]
    }
    openArgs += ["--args", "notify"]
    task.arguments = openArgs
    do {
        try task.run()
    } catch {
        // Spawn failed — silent exit because the watchdog treats
        // notifications as best-effort. We pick a non-zero code so
        // Python's `proc.wait()` can surface it to logs if needed.
        exit(70)
    }
    task.waitUntilExit()
    exit(task.terminationStatus)
}

/// Inner half: runs as a LaunchServices-launched bundle instance with
/// the bundle's Notifications grant. Posts the notification via
/// UNUserNotificationCenter and exits.
private func runNotifyViaLaunchInner() -> Never {
    let env = ProcessInfo.processInfo.environment
    let title = env["DITING_NOTIFY_TITLE"] ?? ""
    let subtitle = env["DITING_NOTIFY_SUBTITLE"] ?? ""
    let body = env["DITING_NOTIFY_BODY"] ?? ""
    let explicitID = env["DITING_NOTIFY_ID"] ?? ""
    let rawUserInfo = env["DITING_NOTIFY_USER_INFO"] ?? ""

    // Defence in depth: even with LSUIElement=true, set the activation
    // policy explicitly so any future regression in the Info.plist
    // doesn't suddenly make notifications flash a Dock icon.
    NSApplication.shared.setActivationPolicy(.prohibited)

    let center = UNUserNotificationCenter.current()
    let group = DispatchGroup()

    group.enter()
    center.getNotificationSettings { settings in
        guard settings.authorizationStatus == .authorized
            || settings.authorizationStatus == .provisional else {
            group.leave()
            return
        }
        let content = UNMutableNotificationContent()
        content.title = title
        if !subtitle.isEmpty {
            content.subtitle = subtitle
        }
        content.body = body
        let userInfo = decodeNotifyUserInfo(rawUserInfo)
        if !userInfo.isEmpty {
            content.userInfo = userInfo
        }
        content.threadIdentifier = "diting-alerts"
        content.sound = .default
        let reqID = collapseIdentifierForNotification(
            title: title,
            body: body,
            explicit: explicitID
        )
        let request = UNNotificationRequest(
            identifier: reqID,
            content: content,
            trigger: nil
        )
        center.add(request) { _ in group.leave() }
    }

    // Best-effort: cap the wait so a stuck notification daemon does
    // not block the calling TUI's watchdog longer than necessary.
    _ = group.wait(timeout: .now() + 1.0)
    exit(0)
}

