// Unified macOS Menu Bar app controller (`diting.app`).
//
// Hosts:
// - Single-instance advisory lock (`~/.diting/menubar.lock`) isolated from
//   short-lived CLI LaunchServices invocations (`scan`, `notify`, `associate`)
// - `NSStatusItem` (`autosaveName = "diting.statusItem"`) with Retina-aligned
//   `25x18 pt` (`2.5 pt` per 8-unit cell) canonical pixel-beast mark + semantic
//   live health indicator dot
// - Event-driven live refresh: in-process `CoreWLAN` + `SCDynamicStore` live
//   Wi-Fi association fallback (`<50ms`), `kqueue` directory watchers on
//   `~/.diting` and `~/.config/diting`, `CWEventDelegate` Wi-Fi notifications,
//   and 1.5s open-popover refresh cadence
// - Non-animated SwiftUI `NSPopover` (`MenuBarPopoverView`) on left-click with
//   native inline `CIQRCodeGenerator` phone pairing, inline 4-plane privacy &
//   router checkup drawer, 7-day network stability summary, daemon controls,
//   and right-click context `NSMenu`

import Cocoa
import CoreBluetooth
import CoreLocation
import CoreWLAN
import Darwin
import Foundation
import SwiftUI
import SystemConfiguration
import UserNotifications

let kOpenSetupNotification = Notification.Name("dev.ccy.diting.openSetup")

private let kRedactedPlaceholderBSSID = "02:00:00:00:00:00"
private let kCachedScanMaxAgeMs: Double = 30_000.0
private let kFreshDaemonStatusMaxAgeS: Double = 15.0

func ditingStateDirURL() -> URL {
    if let raw = ProcessInfo.processInfo.environment["DITING_STATE_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !raw.isEmpty {
        return URL(fileURLWithPath: (raw as NSString).expandingTildeInPath, isDirectory: true)
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".diting", isDirectory: true)
}

func ditingConfigWatchDirURLs() -> [URL] {
    let env = ProcessInfo.processInfo.environment
    var dirs: [URL] = []
    if let explicit = env["DITING_COMPANION_STATE"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !explicit.isEmpty {
        dirs.append(
            URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath)
                .deletingLastPathComponent()
        )
    }
    if let cfgDir = env["DITING_CONFIG_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !cfgDir.isEmpty {
        dirs.append(URL(fileURLWithPath: (cfgDir as NSString).expandingTildeInPath, isDirectory: true))
    } else if let xdg = env["XDG_CONFIG_HOME"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !xdg.isEmpty {
        dirs.append(
            URL(fileURLWithPath: (xdg as NSString).expandingTildeInPath, isDirectory: true)
                .appendingPathComponent("diting", isDirectory: true)
        )
    } else {
        dirs.append(
            FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent(".config/diting", isDirectory: true)
        )
    }
    return dirs
}

func ditingCompanionCandidateURLs() -> [URL] {
    let env = ProcessInfo.processInfo.environment
    if let explicit = env["DITING_COMPANION_STATE"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !explicit.isEmpty {
        return [URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath)]
    }
    if let cfgDir = env["DITING_CONFIG_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !cfgDir.isEmpty {
        return [
            URL(fileURLWithPath: (cfgDir as NSString).expandingTildeInPath, isDirectory: true)
                .appendingPathComponent("diting-companion.json")
        ]
    }
    if let xdg = env["XDG_CONFIG_HOME"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !xdg.isEmpty {
        return [
            URL(fileURLWithPath: (xdg as NSString).expandingTildeInPath, isDirectory: true)
                .appendingPathComponent("diting/diting-companion.json")
        ]
    }
    let home = FileManager.default.homeDirectoryForCurrentUser
    return [
        home.appendingPathComponent(".config/diting/diting-companion.json"),
        ditingStateDirURL().appendingPathComponent("companion.json"),
    ]
}

func ditingCompanionPeersURL(for companionURL: URL) -> URL {
    let dir = companionURL.deletingLastPathComponent()
    let base = companionURL.deletingPathExtension().lastPathComponent
    return dir.appendingPathComponent("\(base).peers.json")
}

func ditingNotificationPrefsURL() -> URL {
    let env = ProcessInfo.processInfo.environment
    if let explicit = env["DITING_NOTIFY_PREFS"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !explicit.isEmpty {
        return URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath)
    }
    if let cfgDir = env["DITING_CONFIG_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !cfgDir.isEmpty {
        return URL(fileURLWithPath: (cfgDir as NSString).expandingTildeInPath, isDirectory: true)
            .appendingPathComponent("notifications.json")
    }
    if let xdg = env["XDG_CONFIG_HOME"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !xdg.isEmpty {
        return URL(fileURLWithPath: (xdg as NSString).expandingTildeInPath, isDirectory: true)
            .appendingPathComponent("diting/notifications.json")
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".config/diting/notifications.json")
}

func readDaemonInventoryHostLabels(stateDir: URL = ditingStateDirURL()) -> [String: String] {
    let invURL = stateDir.appendingPathComponent("daemon-inventory.json")
    guard let data = try? Data(contentsOf: invURL),
          let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let hosts = obj["lan_hosts"] as? [[String: Any]] else {
        return [:]
    }
    var map: [String: String] = [:]
    for h in hosts {
        guard let ip = (h["ip"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
              !ip.isEmpty else {
            continue
        }
        let candidates: [Any?] = [
            h["alias"],
            h["upnp_friendly_name"],
            h["bonjour_name"],
            h["nbns_name"],
            h["hostname"],
            h["vendor"],
        ]
        for c in candidates {
            if let s = (c as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty {
                map[ip] = s
                break
            }
        }
    }
    return map
}

func launchAgentPlistURL() -> URL {
    if let raw = ProcessInfo.processInfo.environment["DITING_LAUNCH_AGENTS_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !raw.isEmpty {
        return URL(fileURLWithPath: (raw as NSString).expandingTildeInPath, isDirectory: true)
            .appendingPathComponent("dev.ccy.diting.daemon.plist")
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/LaunchAgents/dev.ccy.diting.daemon.plist")
}

func menubarLaunchAgentPlistURL() -> URL {
    launchAgentPlistURL()
        .deletingLastPathComponent()
        .appendingPathComponent("dev.ccy.diting.menubar.plist")
}

/// Acquire a non-blocking advisory lock on `<stateDir>/menubar.lock`.
/// Returns the open file descriptor if this process is the sole Menu Bar
/// instance, or `nil` when another Menu Bar GUI instance already holds it.
func acquireMenuBarSingleInstanceLock() -> Int32? {
    let dir = ditingStateDirURL()
    try? FileManager.default.createDirectory(
        at: dir,
        withIntermediateDirectories: true,
        attributes: [.posixPermissions: NSNumber(value: 0o700)]
    )
    let lockPath = dir.appendingPathComponent("menubar.lock").path
    let fd = open(lockPath, O_CREAT | O_RDWR, S_IRUSR | S_IWUSR)
    guard fd >= 0 else { return nil }
    if flock(fd, LOCK_EX | LOCK_NB) != 0 {
        close(fd)
        return nil
    }
    _ = ftruncate(fd, 0)
    let pidText = "\(getpid())\n"
    _ = pidText.withCString { ptr in
        write(fd, ptr, strlen(ptr))
    }
    return fd
}

// MARK: - Live In-Process CoreWLAN + SCDynamicStore Radio Reader

struct LiveRadioSnapshot: Equatable {
    var isAssociated: Bool = false
    var ssid: String? = nil
    var bssid: String? = nil
    var rssiDbm: Int? = nil
}

/// Decode `CachedScanRecord` (`NSKeyedArchiver` bplist under
/// `State:/Network/Interface/<iface>/AirPort`) identically to `_dynamic_store.py`.
func decodeCachedScanRecord(_ data: Data) -> (ssid: String?, bssid: String?) {
    guard !data.isEmpty else { return (nil, nil) }
    guard let unarchiver = try? NSKeyedUnarchiver(forReadingFrom: data) else {
        return (nil, nil)
    }
    unarchiver.requiresSecureCoding = false
    defer { unarchiver.finishDecoding() }
    guard let dict = unarchiver.decodeObject(forKey: NSKeyedArchiveRootObjectKey) as? [String: Any] else {
        return (nil, nil)
    }
    if let ageNum = dict["AGE"] as? NSNumber, ageNum.doubleValue > kCachedScanMaxAgeMs {
        return (nil, nil)
    }
    var ssid: String? = nil
    if let rawSSID = (dict["SSID_STR"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
       !rawSSID.isEmpty {
        ssid = rawSSID
    }
    var bssid: String? = nil
    if let rawBSSID = (dict["BSSID"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
       !rawBSSID.isEmpty,
       rawBSSID.lowercased() != kRedactedPlaceholderBSSID {
        bssid = rawBSSID.lowercased()
    }
    return (ssid, bssid)
}

func readSystemLiveRadio() -> LiveRadioSnapshot {
    var snap = LiveRadioSnapshot()
    let iface = CWWiFiClient.shared().interface()
    let ifaceName = iface?.interfaceName ?? "en0"

    if let rawSSID = iface?.ssid()?.trimmingCharacters(in: .whitespacesAndNewlines),
       !rawSSID.isEmpty {
        snap.ssid = rawSSID
    }
    if let rawBSSID = iface?.bssid()?.trimmingCharacters(in: .whitespacesAndNewlines),
       !rawBSSID.isEmpty,
       rawBSSID.lowercased() != kRedactedPlaceholderBSSID {
        snap.bssid = rawBSSID.lowercased()
    }
    if let rawRSSI = iface?.rssiValue(), rawRSSI < 0 && rawRSSI >= -110 {
        snap.rssiDbm = rawRSSI
    }
    let cwChannel = iface?.wlanChannel()?.channelNumber ?? 0

    var hasActiveChannel = cwChannel > 0
    var hasInterfaceIPv4 = false

    if let store = SCDynamicStoreCreate(nil, "diting.menubar" as CFString, nil, nil) {
        if let airport = SCDynamicStoreCopyValue(
            store,
            "State:/Network/Interface/\(ifaceName)/AirPort" as CFString
        ) as? [String: Any] {
            if let topChan = (airport["CHANNEL"] as? NSNumber)?.intValue, topChan > 0 {
                hasActiveChannel = true
            }
            if (snap.ssid == nil || snap.bssid == nil),
               let csrData = airport["CachedScanRecord"] as? Data {
                let decoded = decodeCachedScanRecord(csrData)
                if snap.ssid == nil { snap.ssid = decoded.ssid }
                if snap.bssid == nil { snap.bssid = decoded.bssid }
            }
        }
        if let ipv4 = SCDynamicStoreCopyValue(
            store,
            "State:/Network/Interface/\(ifaceName)/IPv4" as CFString
        ) as? [String: Any],
           let addrs = ipv4["Addresses"] as? [String],
           let first = addrs.first, !first.isEmpty {
            hasInterfaceIPv4 = true
        }
    }

    snap.isAssociated = snap.ssid != nil
        || snap.bssid != nil
        || snap.rssiDbm != nil
        || (hasActiveChannel && hasInterfaceIPv4)
        || hasInterfaceIPv4
    return snap
}

func parseISO8601EpochSeconds(_ raw: String?) -> Double? {
    guard let raw = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !raw.isEmpty else {
        return nil
    }
    let frac = ISO8601DateFormatter()
    frac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let dt = frac.date(from: raw) {
        return dt.timeIntervalSince1970
    }
    let plain = ISO8601DateFormatter()
    plain.formatOptions = [.withInternetDateTime]
    return plain.date(from: raw)?.timeIntervalSince1970
}

// MARK: - kqueue Directory File Watcher (Survives Atomic Temp + Rename Writes)

final class DirectoryFileWatcher {
    private let directoryURL: URL
    private let debounceInterval: TimeInterval
    private let onChange: () -> Void
    private var fd: Int32 = -1
    private var source: DispatchSourceFileSystemObject?
    private var pendingWork: DispatchWorkItem?

    init(
        directoryURL: URL,
        debounceInterval: TimeInterval = 0.06,
        onChange: @escaping () -> Void
    ) {
        self.directoryURL = directoryURL
        self.debounceInterval = debounceInterval
        self.onChange = onChange
        start()
    }

    deinit {
        stop()
    }

    func start() {
        stop()
        let existed = FileManager.default.fileExists(atPath: directoryURL.path)
        try? FileManager.default.createDirectory(
            at: directoryURL,
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: NSNumber(value: 0o700)]
        )
        let lastComp = directoryURL.lastPathComponent
        if !existed || lastComp == ".diting" || lastComp == "diting" {
            try? FileManager.default.setAttributes(
                [.posixPermissions: NSNumber(value: 0o700)],
                ofItemAtPath: directoryURL.path
            )
        }
        let opened = open(directoryURL.path, O_EVTONLY)
        guard opened >= 0 else { return }
        fd = opened
        let src = DispatchSource.makeFileSystemObjectSource(
            fileDescriptor: opened,
            eventMask: [.write, .rename, .delete, .attrib, .extend],
            queue: .main
        )
        src.setEventHandler { [weak self] in
            self?.scheduleCallback()
        }
        let fdToClose = opened
        src.setCancelHandler {
            close(fdToClose)
        }
        source = src
        src.resume()
    }

    func stop() {
        pendingWork?.cancel()
        pendingWork = nil
        if let src = source {
            source = nil
            fd = -1
            src.cancel()
        } else if fd >= 0 {
            close(fd)
            fd = -1
        }
    }

    private func scheduleCallback() {
        pendingWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            self?.onChange()
        }
        pendingWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + debounceInterval, execute: work)
    }
}

// MARK: - Status Bar Icon & Live Snapshot Assembly

enum StatusBarDotState: Equatable {
    case off
    case healthy
    case warning
    case alert

    var nsColor: NSColor? {
        switch self {
        case .off:
            return nil
        case .healthy:
            return NSColor(srgbRed: 0x22 / 255.0, green: 0xC5 / 255.0, blue: 0x5E / 255.0, alpha: 1.0)
        case .warning:
            return NSColor(srgbRed: 0xFE / 255.0, green: 0xA6 / 255.0, blue: 0x2B / 255.0, alpha: 1.0)
        case .alert:
            return NSColor(srgbRed: 0xEF / 255.0, green: 0x44 / 255.0, blue: 0x44 / 255.0, alpha: 1.0)
        }
    }
}

/// Build a Retina-crisp `25x18 pt` menu-bar image matching canonical
/// `assets/logo-mark.svg` (`viewBox="0 0 72 56"` -> `2.5 pt` per 8-unit cell =
/// `22.5 x 16.25 pt` beast, exact `5 px` grid on 2x Retina) plus a `5.5 pt`
/// semantic live health dot at top-right when `diting daemon` is running.
func makeDitingStatusBarIcon(
    darkMenuBar: Bool,
    daemonRunning: Bool,
    dotState: StatusBarDotState
) -> NSImage {
    let canvasSize = NSSize(width: 25.0, height: 18.0)
    let img = NSImage(size: canvasSize, flipped: true) { _ in
        guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
        ctx.beginTransparencyLayer(auxiliaryInfo: nil)
        defer { ctx.endTransparencyLayer() }

        let ox: CGFloat = 0.5
        let oy: CGFloat = 1.0
        let scale: CGFloat = 22.5 / 72.0  // 0.3125 pt/unit = 2.5 pt per 8-unit pixel cell

        func svgRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
            NSRect(x: ox + x * scale, y: oy + y * scale, width: w * scale, height: h * scale)
        }

        let baseWhite: CGFloat = darkMenuBar ? 1.0 : 0.0
        let alpha: CGFloat = daemonRunning ? 0.92 : (darkMenuBar ? 0.48 : 0.42)
        NSColor(srgbRed: baseWhite, green: baseWhite, blue: baseWhite, alpha: alpha).setFill()

        svgRect(16, 0, 8, 16).fill()
        svgRect(0, 16, 64, 8).fill()
        svgRect(0, 24, 72, 8).fill()
        svgRect(0, 32, 72, 8).fill()
        svgRect(8, 40, 16, 8).fill()
        svgRect(48, 40, 16, 8).fill()
        svgRect(0, 50, 72, 2).fill()

        ctx.saveGState()
        ctx.setBlendMode(.clear)
        ctx.fill(svgRect(8, 24, 8, 8))
        ctx.restoreGState()

        if let dotColor = dotState.nsColor {
            let d: CGFloat = 5.5
            let dotRect = CGRect(x: canvasSize.width - d - 0.5, y: 1.0, width: d, height: d)
            let haloColor = (darkMenuBar ? NSColor.black : NSColor.white).withAlphaComponent(0.78)
            haloColor.setFill()
            NSBezierPath(ovalIn: dotRect.insetBy(dx: -1.0, dy: -1.0)).fill()
            dotColor.setFill()
            NSBezierPath(ovalIn: dotRect).fill()
        }
        return true
    }
    img.isTemplate = false
    return img
}

func dotStateForSnapshot(_ snap: MenuSnapshot) -> StatusBarDotState {
    guard snap.daemonRunning else { return .off }
    if !snap.isAssociated { return .alert }
    if let loss = snap.wanLossPct, loss >= 20.0 { return .alert }
    if snap.isSSIDRedacted { return .warning }
    // Unconfirmed LAN peers are expected on shared office/public networks; only
    // warn on the Menu Bar status dot when operating in `home` (or unset) scene.
    let activeScene = (snap.scene ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    let isSharedScene = activeScene == "office" || activeScene == "public"
    if !isSharedScene, let unconf = snap.weekly?.unconfirmedLanCount, unconf > 0 {
        return .warning
    }
    return .healthy
}

/// Verify daemon liveness using a non-blocking `flock(LOCK_EX | LOCK_NB)` probe on
/// `<stateDir>/daemon.flock` when present (falling back to `kill(pid, 0)` only when
/// `daemon.flock` is absent in synthetic unit tests) so recycled PIDs never fake `"running"`.
func isDaemonAliveInStateDir(_ dir: URL, pid: Int) -> Bool {
    guard pid > 0 else { return false }
    let flockPath = dir.appendingPathComponent("daemon.flock").path
    if FileManager.default.fileExists(atPath: flockPath) {
        let fd = open(flockPath, O_RDONLY)
        if fd >= 0 {
            defer { close(fd) }
            if flock(fd, LOCK_EX | LOCK_NB) != 0 {
                let err = errno
                if err == EWOULDBLOCK || err == EAGAIN {
                    return true
                }
            } else {
                _ = flock(fd, LOCK_UN)
                return false
            }
        }
    }
    return kill(pid_t(pid), 0) == 0
}

func readLiveMenuSnapshot(
    radioProvider: () -> LiveRadioSnapshot = readSystemLiveRadio,
    nowEpoch: Double = Date().timeIntervalSince1970
) -> MenuSnapshot {
    var snap = MenuSnapshot()
    let dir = ditingStateDirURL()
    snap.plistInstalled = FileManager.default.fileExists(atPath: launchAgentPlistURL().path)
    snap.version = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? ""

    // Verify live daemon via `daemon.flock` kernel lock (fallback `kill(pid, 0)` when
    // `daemon.flock` is absent in synthetic tests) so crashed daemons or recycled PIDs
    // never report running.
    let lockURL = dir.appendingPathComponent("daemon.lock")
    if let data = try? Data(contentsOf: lockURL),
       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let pid = obj["pid"] as? Int, pid > 0 {
        if isDaemonAliveInStateDir(dir, pid: pid) {
            snap.daemonRunning = true
            snap.daemonPid = pid
        }
    }

    let statusURL = dir.appendingPathComponent("daemon-status.json")
    let statusObj: [String: Any]? = {
        guard let data = try? Data(contentsOf: statusURL) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }()

    if let statusObj {
        if let ver = statusObj["version"] as? String, !ver.isEmpty, snap.version.isEmpty {
            snap.version = ver
        }
        if let ro = statusObj["recent_outages"] as? Int {
            snap.recentOutages = ro
        }
        snap.weekly = WeeklySummarySnapshot.parse(statusObj["weekly_summary"] as? [String: Any])
        if let rawNP = statusObj["notification_prefs"] as? [String: Any] {
            snap.notificationPrefs = NotificationPrefsSnapshot.parse(rawNP, nowEpoch: nowEpoch)
        }
    }

    let prefsURL = ditingNotificationPrefsURL()
    if let pData = try? Data(contentsOf: prefsURL),
       let pObj = (try? JSONSerialization.jsonObject(with: pData)) as? [String: Any] {
        snap.notificationPrefs = NotificationPrefsSnapshot.parse(pObj, nowEpoch: nowEpoch)
    }

    let liveRadio = radioProvider()

    if snap.daemonRunning {
        let updatedEpoch = parseISO8601EpochSeconds(statusObj?["updated_at"] as? String)
        let isFreshStatus: Bool = {
            guard let obj = statusObj,
                  (obj["running"] as? Bool) != false,
                  (obj["warming_up"] as? Bool) != true else {
                return false
            }
            guard let ts = updatedEpoch else { return true }
            return (nowEpoch - ts) <= kFreshDaemonStatusMaxAgeS
        }()

        if isFreshStatus, let obj = statusObj {
            if let ls = obj["link_state"] as? String, !ls.isEmpty { snap.linkState = ls }
            if let s = obj["ssid"] as? String, !s.isEmpty { snap.ssid = s }
            if let r = obj["rssi_dbm"] as? Int { snap.rssiDbm = r }
            if let g = obj["gateway_rtt_ms"] as? Double { snap.gatewayRttMs = g }
            else if let gi = obj["gateway_rtt_ms"] as? Int { snap.gatewayRttMs = Double(gi) }
            if let w = obj["wan_rtt_ms"] as? Double { snap.wanRttMs = w }
            else if let wi = obj["wan_rtt_ms"] as? Int { snap.wanRttMs = Double(wi) }
            if let wl = obj["wan_loss_pct"] as? Double { snap.wanLossPct = wl }
            else if let wli = obj["wan_loss_pct"] as? Int { snap.wanLossPct = Double(wli) }
            if let lc = obj["lan_count"] as? Int { snap.lanCount = lc }
            if let bc = obj["ble_count"] as? Int { snap.bleCount = bc }
            if let sc = obj["scene"] as? String, !sc.isEmpty { snap.scene = sc }
        } else if let obj = statusObj, (obj["running"] as? Bool) != false {
            // Even when daemon-status.json is warming up or temporarily stale,
            // keep scene + last inventory counts rather than dropping to 0, while
            // letting in-process CoreWLAN drive live Wi-Fi link truth below.
            if let lc = obj["lan_count"] as? Int { snap.lanCount = lc }
            if let bc = obj["ble_count"] as? Int { snap.bleCount = bc }
            if let sc = obj["scene"] as? String, !sc.isEmpty { snap.scene = sc }
        }

        // Overlay in-process CoreWLAN/SCDynamicStore live radio truth whenever
        // daemon-status.json is warming up, stale, or missing SSID/RSSI, or when
        // CoreWLAN reports an active Wi-Fi transition before the next file flush.
        if !isFreshStatus {
            snap.linkState = liveRadio.isAssociated ? "associated" : "disassociated"
            snap.ssid = liveRadio.ssid
            snap.rssiDbm = liveRadio.rssiDbm
        } else if liveRadio.isAssociated {
            if !snap.isAssociated {
                snap.linkState = "associated"
            }
            if snap.ssid == nil || snap.ssid?.isEmpty == true {
                snap.ssid = liveRadio.ssid
            }
            if let liveRSSI = liveRadio.rssiDbm {
                snap.rssiDbm = liveRSSI
            }
        }
    } else {
        // Daemon stopped: never show frozen historical RTT/LAN/BLE, but DO show
        // real-time local Wi-Fi association + SSID + RSSI from in-process CoreWLAN.
        snap.linkState = liveRadio.isAssociated ? "associated" : "disassociated"
        snap.ssid = liveRadio.ssid
        snap.rssiDbm = liveRadio.rssiDbm
    }

    // Read diting-companion.json directly as the single ground truth for pairing & camera
    // state so `diting companion unpair` while the daemon is stopped reflects immediately.
    snap.companionPaired = false
    snap.companionAwaitingScan = false
    snap.companionPeers = []
    snap.cameraEnabled = false
    for compURL in ditingCompanionCandidateURLs() {
        if let data = try? Data(contentsOf: compURL),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            let relay = (obj["relay_url"] as? String) ?? ""
            let chan = (obj["channel"] as? String) ?? (obj["channel_id"] as? String) ?? ""
            if !relay.isEmpty && !chan.isEmpty {
                snap.companionPaired = true
                snap.cameraEnabled = (obj["camera_enabled"] as? Bool) ?? false
                snap.companionChannel = chan
                snap.companionRelayURL = relay
                let ver = (obj["version"] as? Int) ?? 4
                let keyB64 = (obj["key_b64"] as? String) ?? ""
                let fp = obj["fingerprint"] as? String
                snap.companionQRURI = buildDitingPairingURI(
                    version: ver,
                    channel: chan,
                    keyB64: keyB64,
                    relayURL: relay,
                    fingerprint: fp
                )
                let peersURL = ditingCompanionPeersURL(for: compURL)
                if let peersData = try? Data(contentsOf: peersURL) {
                    snap.companionPeers = CompanionPeerItem.parseList(peersData, expectedChannel: chan)
                }
                snap.companionAwaitingScan = snap.companionPeers.isEmpty
                break
            }
        }
    }

    return snap
}

/// Locate the `diting` CLI executable across dev checkouts and user installs.
func resolveDitingCLI() -> String? {
    let fm = FileManager.default
    if let override = ProcessInfo.processInfo.environment["DITING_CLI_BIN"],
       fm.isExecutableFile(atPath: override) {
        return override
    }
    let bundlePath = Bundle.main.bundleURL.path
    let bundleParent = Bundle.main.bundleURL
        .deletingLastPathComponent()
        .deletingLastPathComponent()
    let repoVenv = bundleParent.appendingPathComponent(".venv/bin/diting").path
    let prefixBin = bundleParent.appendingPathComponent("bin/diting").path
    let prefixLibexec = bundleParent.appendingPathComponent("libexec/diting/diting").path
    let home = fm.homeDirectoryForCurrentUser.path
    let isAppsInstall = bundlePath.hasPrefix("/Applications/")
        || bundlePath.hasPrefix("\(home)/Applications/")
    let localBins = [
        "\(home)/.local/bin/diting",
        "\(home)/.local/share/diting/libexec/diting/diting",
    ]
    let brewBins = [
        "/opt/homebrew/bin/diting",
        "/usr/local/bin/diting",
    ]
    let candidates = [repoVenv, prefixBin, prefixLibexec]
        + (isAppsInstall ? (brewBins + localBins) : (localBins + brewBins))
    for path in candidates where fm.isExecutableFile(atPath: path) {
        return path
    }
    if let pathEnv = ProcessInfo.processInfo.environment["PATH"] {
        for dir in pathEnv.split(separator: ":") {
            let p = "\(dir)/diting"
            if fm.isExecutableFile(atPath: p) {
                return p
            }
        }
    }
    return nil
}

func shellSingleQuote(_ s: String) -> String {
    "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'"
}

/// Build a self-cleaning POSIX `.command` script for Terminal.app launch.
/// Exports `DITING_LANG` on its own line prior to `exec` so POSIX `/bin/sh`
/// never misinterprets an inline environment assignment as a command path.
func buildTerminalLaunchScript(
    cliPath: String,
    subargs: [String],
    lang: String,
    holdOnExit: Bool
) -> String {
    let langVal = (lang == "zh") ? "zh" : "en"
    let cmdLine = ([cliPath] + subargs).map(shellSingleQuote).joined(separator: " ")
    var script = "#!/bin/sh\n/bin/rm -f \"$0\"\nexport DITING_LANG=\(langVal)\n"
    script += "if [ -t 1 ] && [ -n \"${TERM:-}\" ]; then /usr/bin/clear 2>/dev/null || true; fi\n"
    if holdOnExit {
        let prompt = (langVal == "zh") ? "[按回车键关闭窗口]" : "[Press Return to close]"
        script += "\(cmdLine)\nprintf '\\n\(prompt)\\n'\nread -r _\n"
    } else {
        script += "exec \(cmdLine)\n"
    }
    return script
}

final class MenuBarController: NSObject, NSMenuDelegate, NSPopoverDelegate, CWEventDelegate {
    private let statusItem: NSStatusItem
    private let popover = NSPopover()
    private let contextMenu = NSMenu()
    let viewModel = MenuBarViewModel()
    var cliTimeoutSeconds: TimeInterval = 35.0
    var currentPopoverBehavior: NSPopover.Behavior { popover.behavior }
    private let onOpenSetup: () -> Void
    private let radioProvider: () -> LiveRadioSnapshot
    private let terminalOpener: (URL) -> Bool
    private let enableAutoBundleUpgradeRelaunch: Bool
    private let startupBundleVersion: String
    private let startupExecutableInode: UInt64?
    private var scheduledUpgradeRelaunch: Bool = false
    private var activeCheckupProcess: Process?
    private var activeCheckupGeneration: Int = 0
    private var activeDevicesGeneration: Int = 0
    private var activeHistoryGeneration: Int = 0
    private var isReportCopyBusy = false
    private var isHistoryCopyBusy = false
    private var isNotifyBusy = false
    private var refreshTimer: Timer?
    private var fileWatchers: [DirectoryFileWatcher] = []
    private var systemSleeping = false
    private var monitoringWiFiEvents = false

    init(
        onOpenSetup: @escaping () -> Void,
        statusBar: NSStatusBar = .system,
        radioProvider: @escaping () -> LiveRadioSnapshot = readSystemLiveRadio,
        enableSystemObservers: Bool = true,
        terminalOpener: @escaping (URL) -> Bool = MenuBarController.defaultOpenInTerminal
    ) {
        self.onOpenSetup = onOpenSetup
        self.radioProvider = radioProvider
        self.terminalOpener = terminalOpener
        self.enableAutoBundleUpgradeRelaunch = enableSystemObservers
        self.startupBundleVersion = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? ""
        self.startupExecutableInode = {
            guard let exePath = Bundle.main.executableURL?.path else { return nil }
            var st = stat()
            return (stat(exePath, &st) == 0) ? st.st_ino : nil
        }()
        self.statusItem = (statusBar === NSStatusBar.system)
            ? NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
            : statusBar.statusItem(withLength: NSStatusItem.variableLength)
        super.init()

        installEditMenu()
        statusItem.autosaveName = "diting.statusItem"
        if let btn = statusItem.button {
            btn.target = self
            btn.action = #selector(handleStatusItemClick)
            btn.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }

        contextMenu.autoenablesItems = false
        contextMenu.delegate = self

        // Non-animated SwiftUI NSPopover (`sizingOptions = [.preferredContentSize]`)
        // avoids AppKit mid-transition clipping when inline QR / Checkup drawers expand.
        popover.animates = false
        popover.behavior = .transient
        popover.delegate = self
        let host = NSHostingController(rootView: MenuBarPopoverView(vm: viewModel))
        host.sizingOptions = [.preferredContentSize]
        popover.contentViewController = host

        wireViewModelCallbacks()
        refreshState()
        installDirectoryWatchers()
        if enableSystemObservers {
            startRefreshTimer()
            observeSystemSleep()
            startWiFiEventMonitoring()
        }
    }

    deinit {
        refreshTimer?.invalidate()
        fileWatchers.removeAll()
        if popover.isShown {
            popover.performClose(nil)
        }
        NSStatusBar.system.removeStatusItem(statusItem)
        if monitoringWiFiEvents {
            try? CWWiFiClient.shared().stopMonitoringAllEvents()
        }
        NSWorkspace.shared.notificationCenter.removeObserver(self)
    }

    private static func defaultOpenInTerminal(_ scriptURL: URL) -> Bool {
        let openTask = Process()
        openTask.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        openTask.arguments = ["-a", "Terminal", scriptURL.path]
        do {
            try openTask.run()
            openTask.waitUntilExit()
            return openTask.terminationStatus == 0
        } catch {
            return false
        }
    }

    func refreshNow() {
        refreshState()
    }

    func popUpMenu() {
        if !popover.isShown {
            togglePopover()
        }
    }

    /// Route a clicked macOS notification banner directly into the matching Menu Bar drawer.
    func routeNotificationClick(userInfo: [AnyHashable: Any]) {
        let explicitDrawer = (userInfo["drawer"] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased() ?? ""
        let rawCategory = (userInfo["category"] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        let drawer: String = {
            if !explicitDrawer.isEmpty {
                return explicitDrawer
            }
            if rawCategory == "devices" { return "devices" }
            if rawCategory == "security" { return "checkup" }
            return "history"
        }()
        if enableAutoBundleUpgradeRelaunch {
            popUpMenu()
            if popover.isShown {
                NSApp.activate(ignoringOtherApps: true)
                popover.contentViewController?.view.window?.makeKey()
            }
        }
        viewModel.openDrawerForNotification(drawer: drawer, category: rawCategory)
    }

    func menuWillOpen(_ menu: NSMenu) {
        rebuildContextMenu()
    }

    func popoverWillShow(_ notification: Notification) {
        refreshState()
        if enableAutoBundleUpgradeRelaunch {
            startRefreshTimer()
        }
    }

    func popoverDidClose(_ notification: Notification) {
        if enableAutoBundleUpgradeRelaunch {
            startRefreshTimer()
        }
    }

    // MARK: - Edit Menu (enables Cmd+C / Cmd+A inside LSUIElement popover)

    private func installEditMenu() {
        let mainMenu = NSMenu()
        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu(title: "diting")
        appItem.submenu = appMenu
        appMenu.addItem(NSMenuItem(
            title: "Close Window",
            action: #selector(NSWindow.performClose(_:)),
            keyEquivalent: "w"
        ))

        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        editItem.submenu = edit
        let entries: [(String, String, String)] = [
            ("Cut", "cut:", "x"),
            ("Copy", "copy:", "c"),
            ("Paste", "paste:", "v"),
            ("Select All", "selectAll:", "a"),
        ]
        for (title, sel, key) in entries {
            edit.addItem(NSMenuItem(title: title, action: NSSelectorFromString(sel), keyEquivalent: key))
        }
        NSApp.mainMenu = mainMenu
    }

    // MARK: - Status Item Click & Popover Presentation

    @objc private func handleStatusItemClick() {
        let ev = NSApp.currentEvent
        let isRightClick = (ev?.type == .rightMouseUp)
            || (ev?.type == .leftMouseUp && ev?.modifierFlags.contains(.control) == true)
        if isRightClick {
            showContextMenu()
        } else {
            togglePopover()
        }
    }

    private func togglePopover() {
        if popover.isShown {
            popover.performClose(nil)
            return
        }
        guard let button = statusItem.button else { return }
        refreshState()
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
    }

    private func showContextMenu() {
        if popover.isShown {
            popover.performClose(nil)
        }
        rebuildContextMenu()
        statusItem.menu = contextMenu
        statusItem.button?.performClick(nil)
        statusItem.menu = nil
    }

    private func rebuildContextMenu() {
        let zh = detectHelperLang() == .zh
        let snap = readLiveMenuSnapshot(radioProvider: radioProvider)
        let cliOK = resolveDitingCLI() != nil
        contextMenu.removeAllItems()

        let tuiItem = NSMenuItem(
            title: zh ? "在终端打开 TUI 面板…" : "Open TUI in Terminal…",
            action: #selector(handleOpenTUI),
            keyEquivalent: "t"
        )
        tuiItem.target = self
        tuiItem.isEnabled = cliOK
        contextMenu.addItem(tuiItem)

        let checkupItem = NSMenuItem(
            title: zh ? "房间隐私与路由体检" : "Privacy & Router Checkup",
            action: #selector(handleContextMenuCheckup),
            keyEquivalent: ""
        )
        checkupItem.target = self
        checkupItem.isEnabled = cliOK
        contextMenu.addItem(checkupItem)

        let devicesItem = NSMenuItem(
            title: zh ? "设备核查与信任管理" : "Device Review & Trust",
            action: #selector(handleContextMenuDevices),
            keyEquivalent: ""
        )
        devicesItem.target = self
        devicesItem.isEnabled = cliOK
        contextMenu.addItem(devicesItem)

        let historyItem = NSMenuItem(
            title: zh ? "历史活动与断网日志" : "Activity & Outage Log",
            action: #selector(handleContextMenuHistory),
            keyEquivalent: ""
        )
        historyItem.target = self
        historyItem.isEnabled = cliOK
        contextMenu.addItem(historyItem)

        let daemonItem = NSMenuItem(
            title: snap.daemonRunning
                ? (zh ? "停止后台守护进程" : "Stop Daemon")
                : (zh ? "启动后台守护进程" : "Start Daemon"),
            action: #selector(handleToggleDaemon),
            keyEquivalent: ""
        )
        daemonItem.target = self
        daemonItem.isEnabled = cliOK
        contextMenu.addItem(daemonItem)

        let permItem = NSMenuItem(
            title: zh ? "权限设置…" : "Permissions Setup…",
            action: #selector(handleOpenPermissions),
            keyEquivalent: ""
        )
        permItem.target = self
        contextMenu.addItem(permItem)

        contextMenu.addItem(.separator())

        let quitItem = NSMenuItem(
            title: zh ? "退出 diting 菜单栏" : "Quit diting Menu Bar",
            action: #selector(handleQuit),
            keyEquivalent: "q"
        )
        quitItem.target = self
        contextMenu.addItem(quitItem)
    }

    // MARK: - Event-Driven Watchers, CoreWLAN Delegate & Sleep Hygiene

    private func installDirectoryWatchers() {
        fileWatchers.removeAll()
        var seenPaths = Set<String>()
        let candidateDirs = [ditingStateDirURL()] + ditingConfigWatchDirURLs()
        for dir in candidateDirs {
            let stdPath = dir.standardizedFileURL.path
            guard seenPaths.insert(stdPath).inserted else { continue }
            let watcher = DirectoryFileWatcher(directoryURL: dir, debounceInterval: 0.06) { [weak self] in
                self?.refreshState()
            }
            fileWatchers.append(watcher)
        }
    }

    private func startWiFiEventMonitoring() {
        let client = CWWiFiClient.shared()
        client.delegate = self
        let events: [CWEventType] = [
            .ssidDidChange,
            .bssidDidChange,
            .linkDidChange,
            .linkQualityDidChange,
            .powerDidChange,
            .modeDidChange,
        ]
        for ev in events {
            if (try? client.startMonitoringEvent(with: ev)) != nil {
                monitoringWiFiEvents = true
            }
        }
    }

    private func handleWiFiSystemEvent() {
        DispatchQueue.main.async { [weak self] in
            guard let self, !self.systemSleeping else { return }
            self.refreshState()
        }
    }

    func ssidDidChangeForWiFiInterface(withName interfaceName: String) { handleWiFiSystemEvent() }
    func bssidDidChangeForWiFiInterface(withName interfaceName: String) { handleWiFiSystemEvent() }
    func linkDidChangeForWiFiInterface(withName interfaceName: String) { handleWiFiSystemEvent() }
    func linkQualityDidChangeForWiFiInterface(withName interfaceName: String, rssi: Int, transmitRate: Double) {
        handleWiFiSystemEvent()
    }
    func powerStateDidChangeForWiFiInterface(withName interfaceName: String) { handleWiFiSystemEvent() }
    func modeDidChangeForWiFiInterface(withName interfaceName: String) { handleWiFiSystemEvent() }

    private func startRefreshTimer() {
        refreshTimer?.invalidate()
        guard !systemSleeping else { return }
        let interval: TimeInterval = popover.isShown ? 1.5 : 15.0
        refreshTimer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            self?.refreshState()
        }
    }

    private func observeSystemSleep() {
        let nc = NSWorkspace.shared.notificationCenter
        nc.addObserver(
            forName: NSWorkspace.willSleepNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.systemSleeping = true
            self?.refreshTimer?.invalidate()
            self?.refreshTimer = nil
        }
        nc.addObserver(
            forName: NSWorkspace.didWakeNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.systemSleeping = false
            self?.refreshState()
            self?.startRefreshTimer()
        }
    }

    private func refreshState() {
        let snap = readLiveMenuSnapshot(radioProvider: radioProvider)
        let cliOK = resolveDitingCLI() != nil
        viewModel.applySnapshot(snap, cliAvailable: cliOK)
        updateStatusBarIcon(snap)
        maybeRelaunchIfBundleUpgradedOnDisk()
    }

    /// Detect when an upgrade (`install.sh`, `brew upgrade --cask diting`, or `diting update`)
    /// replaced `diting.app` on disk while this older `diting-app` process remained in memory,
    /// and cleanly hand over to the upgraded bundle when idle.
    private func maybeRelaunchIfBundleUpgradedOnDisk() {
        guard enableAutoBundleUpgradeRelaunch,
              !scheduledUpgradeRelaunch,
              !popover.isShown,
              !viewModel.checkupRunning,
              !viewModel.pairingBusy,
              !viewModel.daemonBusy else {
            return
        }
        let bundleURL = Bundle.main.bundleURL
        guard bundleURL.pathExtension == "app" else { return }
        var changed = false
        let infoURL = bundleURL.appendingPathComponent("Contents/Info.plist")
        if let dict = NSDictionary(contentsOf: infoURL) as? [String: Any],
           let diskVer = (dict["CFBundleShortVersionString"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
           !diskVer.isEmpty,
           !startupBundleVersion.isEmpty,
           diskVer != startupBundleVersion {
            changed = true
        }
        if !changed, let startIno = startupExecutableInode, let exePath = Bundle.main.executableURL?.path {
            var st = stat()
            if stat(exePath, &st) == 0 && st.st_ino != startIno {
                changed = true
            }
        }
        guard changed else { return }
        scheduledUpgradeRelaunch = true
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/sh")
        task.arguments = ["-c", "sleep 0.35; /usr/bin/open -g -n \"$1\"", "relaunch", bundleURL.path]
        try? task.run()
        NSApp.terminate(nil)
    }

    private func updateStatusBarIcon(_ snap: MenuSnapshot) {
        guard let btn = statusItem.button else { return }
        let dark = btn.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let dot = dotStateForSnapshot(snap)
        btn.image = makeDitingStatusBarIcon(
            darkMenuBar: dark,
            daemonRunning: snap.daemonRunning,
            dotState: dot
        )
        let zh = detectHelperLang() == .zh
        let wifiPart: String = {
            if let ssid = snap.ssid, !ssid.isEmpty {
                let rssiPart = snap.rssiDbm.map { " · \($0) dBm" } ?? ""
                return "\(ssid)\(rssiPart)"
            }
            if snap.isAssociated {
                return zh ? "Wi-Fi 已连接" : "Wi-Fi associated"
            }
            return zh ? "未连接 Wi-Fi" : "Wi-Fi disconnected"
        }()
        if snap.daemonRunning {
            btn.toolTip = "diting · \(wifiPart)"
        } else {
            let paused = zh ? "守护进程未运行" : "daemon stopped"
            btn.toolTip = "diting · \(wifiPart) (\(paused))"
        }
    }

    // MARK: - ViewModel Action Wiring

    private func wireViewModelCallbacks() {
        viewModel.onToggleDaemon = { [weak self] in self?.handleToggleDaemon() }
        viewModel.onRestartDaemon = { [weak self] in self?.handleRestartDaemon() }
        viewModel.onToggleLoginItem = { [weak self] in self?.handleToggleLoginAgent() }
        viewModel.onSetNotificationMode = { [weak self] mode in self?.handleSetNotificationMode(mode) }
        viewModel.onSnoozeNotifications = { [weak self] dur in self?.handleSnoozeNotifications(dur) }
        viewModel.onResumeNotifications = { [weak self] in self?.handleResumeNotifications() }
        viewModel.onToggleDesktopBanners = { [weak self] in self?.handleToggleDesktopBanners() }
        viewModel.onToggleMobilePush = { [weak self] in self?.handleToggleMobilePush() }
        viewModel.onMintOrRotatePairing = { [weak self] in self?.mintOrRotatePairing() }
        viewModel.onUnpair = { [weak self] in self?.unpairCompanion() }
        viewModel.onToggleCamera = { [weak self] in self?.handleToggleCamera() }
        viewModel.onCopyWeeklyReport = { [weak self] in self?.copyWeeklyReportMarkdown() }
        viewModel.onOpenTUI = { [weak self] in
            self?.popover.performClose(nil)
            self?.handleOpenTUI()
        }
        viewModel.onRunCheckup = { [weak self] in
            self?.runInlineCheckup()
        }
        viewModel.onCancelCheckup = { [weak self] hideDrawer in
            self?.cancelInlineCheckup(hideDrawer: hideDrawer)
        }
        viewModel.onCopyCheckupReport = { [weak self] in
            self?.copyCheckupReportMarkdown()
        }
        viewModel.onLoadDevices = { [weak self] in
            self?.loadInlineDevices()
        }
        viewModel.onSetDeviceTrust = { [weak self] target, action in
            self?.mutateDeviceTrust(target: target, action: action)
        }
        viewModel.onTrustActiveDevices = { [weak self] in
            self?.trustAllActiveDevices()
        }
        viewModel.onLoadHistory = { [weak self] since, category in
            self?.loadInlineHistory(since: since, category: category)
        }
        viewModel.onCopyHistoryMarkdown = { [weak self] since, category, search in
            self?.copyHistoryMarkdown(since: since, category: category, search: search)
        }
        viewModel.onOpenRouterAdmin = { [weak self] gwIP in
            self?.openRouterAdmin(gatewayIP: gwIP)
        }
        viewModel.onOpenPermissions = { [weak self] in
            self?.popover.performClose(nil)
            self?.handleOpenPermissions()
        }
        viewModel.onQuit = { [weak self] in self?.handleQuit() }
    }

    // MARK: - CLI Invocations

    private func runDitingCapture(
        _ subargs: [String],
        timeout: TimeInterval? = nil,
        onProcessStarted: ((Process) -> Void)? = nil,
        completion: @escaping (_ status: Int32, _ stdout: String, _ stderr: String) -> Void
    ) {
        let zh = viewModel.zh || (detectHelperLang() == .zh)
        guard let cli = resolveDitingCLI() else {
            let msg = zh ? "未找到 diting 命令行工具" : "diting CLI not found"
            DispatchQueue.main.async {
                completion(127, "", msg)
            }
            return
        }
        let lang = zh ? "zh" : "en"
        let effectiveTimeout = timeout ?? cliTimeoutSeconds
        DispatchQueue.global(qos: .userInitiated).async {
            let task = Process()
            task.executableURL = URL(fileURLWithPath: cli)
            task.arguments = subargs
            var env = ProcessInfo.processInfo.environment
            env["DITING_LANG"] = lang
            env.removeValue(forKey: "MallocStackLogging")
            env.removeValue(forKey: "MallocStackLoggingNoCompact")
            env.removeValue(forKey: "MallocStackLoggingDirectory")
            task.environment = env
            let outPipe = Pipe()
            let errPipe = Pipe()
            task.standardOutput = outPipe
            task.standardError = errPipe
            do {
                try task.run()
            } catch {
                DispatchQueue.main.async {
                    completion(1, "", error.localizedDescription)
                }
                return
            }
            if let onProcessStarted {
                DispatchQueue.main.async {
                    onProcessStarted(task)
                }
            }

            let stateLock = NSLock()
            var didTimeout = false
            let watchdog = DispatchWorkItem {
                if task.isRunning {
                    stateLock.lock()
                    didTimeout = true
                    stateLock.unlock()
                    task.terminate()
                    let pid = task.processIdentifier
                    DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 0.25) {
                        if task.isRunning && pid > 0 {
                            _ = kill(pid, SIGKILL)
                        }
                    }
                }
            }
            if effectiveTimeout > 0 {
                DispatchQueue.global(qos: .utility).asyncAfter(
                    deadline: .now() + effectiveTimeout,
                    execute: watchdog
                )
            }

            var outData = Data()
            var errData = Data()
            let pipeGroup = DispatchGroup()
            pipeGroup.enter()
            DispatchQueue.global(qos: .userInitiated).async {
                outData = outPipe.fileHandleForReading.readDataToEndOfFile()
                pipeGroup.leave()
            }
            pipeGroup.enter()
            DispatchQueue.global(qos: .userInitiated).async {
                errData = errPipe.fileHandleForReading.readDataToEndOfFile()
                pipeGroup.leave()
            }

            pipeGroup.wait()
            task.waitUntilExit()
            watchdog.cancel()

            stateLock.lock()
            let timedOut = didTimeout
            stateLock.unlock()

            let outStr = String(data: outData, encoding: .utf8) ?? ""
            var errStr = String(data: errData, encoding: .utf8) ?? ""
            if timedOut && errStr.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                let secs = max(1, Int(effectiveTimeout.rounded()))
                errStr = zh
                    ? "命令执行超时（超过 \(secs) 秒）"
                    : "Command timed out after \(secs)s"
            }
            let status: Int32 = timedOut ? 124 : task.terminationStatus
            DispatchQueue.main.async {
                completion(status, outStr, errStr)
            }
        }
    }

    private func parseCLIError(_ stderr: String, fallback: String) -> String {
        let trimmed = stderr.trimmingCharacters(in: .whitespacesAndNewlines)
        if let data = trimmed.data(using: .utf8),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let err = obj["error"] as? String, !err.isEmpty {
            return err
        }
        return trimmed.isEmpty ? fallback : trimmed
    }

    func runInlineCheckup() {
        guard !viewModel.checkupRunning else { return }
        activeCheckupGeneration += 1
        let gen = activeCheckupGeneration
        viewModel.pairingExpanded = false
        viewModel.notificationsExpanded = false
        viewModel.devicesExpanded = false
        viewModel.historyExpanded = false
        viewModel.checkupExpanded = true
        viewModel.checkupRunning = true
        viewModel.checkupCancelled = false
        viewModel.checkupError = nil
        popover.behavior = .semitransient

        runDitingCapture(
            ["checkup", "--duration", "8s", "--json"],
            onProcessStarted: { [weak self] proc in
                guard let self, self.activeCheckupGeneration == gen else {
                    if proc.isRunning { proc.terminate() }
                    return
                }
                self.activeCheckupProcess = proc
            }
        ) { [weak self] code, out, err in
            guard let self, self.activeCheckupGeneration == gen else { return }
            self.activeCheckupProcess = nil
            self.viewModel.checkupRunning = false
            self.popover.behavior = .transient
            let hostLabels = readDaemonInventoryHostLabels()
            if let data = out.data(using: .utf8),
               let parsed = CheckupReportSnapshot.parse(data, hostLabelsByIP: hostLabels) {
                self.viewModel.checkupReport = parsed
                self.viewModel.checkupError = nil
                return
            }
            if code != 0 {
                let fb = self.viewModel.zh ? "隐私体检执行失败" : "checkup failed"
                self.viewModel.checkupError = self.parseCLIError(err, fallback: fb)
            } else {
                self.viewModel.checkupError = self.viewModel.zh
                    ? "未能解析体检结果 JSON"
                    : "Unable to parse checkup JSON output"
            }
        }
    }

    func cancelInlineCheckup(hideDrawer: Bool = false) {
        activeCheckupGeneration += 1
        if let proc = activeCheckupProcess {
            activeCheckupProcess = nil
            if proc.isRunning {
                proc.terminate()
                let pid = proc.processIdentifier
                DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 0.2) {
                    if proc.isRunning && pid > 0 {
                        _ = kill(pid, SIGKILL)
                    }
                }
            }
        }
        viewModel.checkupRunning = false
        viewModel.checkupError = nil
        if hideDrawer {
            viewModel.checkupExpanded = false
            viewModel.checkupCancelled = false
        } else {
            viewModel.checkupCancelled = (viewModel.checkupReport == nil)
        }
        popover.behavior = .transient
    }

    func copyCheckupReportMarkdown() {
        guard let rep = viewModel.checkupReport else { return }
        let md = rep.formattedMarkdown(zh: viewModel.zh)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(md, forType: .string)
        viewModel.copiedCheckup = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
            self?.viewModel.copiedCheckup = false
        }
    }

    func mintOrRotatePairing() {
        guard !viewModel.pairingBusy else { return }
        viewModel.pairingBusy = true
        viewModel.inlineNotice = nil
        runDitingCapture(["companion", "pair", "--json"]) { [weak self] code, out, err in
            guard let self else { return }
            self.viewModel.pairingBusy = false
            guard code == 0,
                  let data = out.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let qrURI = obj["qr_uri"] as? String,
                  let chan = obj["channel"] as? String,
                  let relay = obj["relay_url"] as? String else {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "生成配对通道失败" : "companion pair failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            self.refreshState()
            self.viewModel.handleMintedPairing(qrURI: qrURI, channel: chan, relayURL: relay)
        }
    }

    func unpairCompanion() {
        guard !viewModel.pairingBusy else { return }
        viewModel.pairingBusy = true
        viewModel.inlineNotice = nil
        runDitingCapture(["companion", "unpair", "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.pairingBusy = false
            self.viewModel.confirmUnpair = false
            self.viewModel.confirmRotate = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "解除手机配对失败" : "companion unpair failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            self.viewModel.pairingExpanded = false
            self.refreshState()
        }
    }

    func copyWeeklyReportMarkdown() {
        guard !isReportCopyBusy else { return }
        isReportCopyBusy = true
        runDitingCapture(["report", "--markdown"]) { [weak self] code, out, err in
            guard let self else { return }
            self.isReportCopyBusy = false
            let trimmed = out.trimmingCharacters(in: .whitespacesAndNewlines)
            guard code == 0, !trimmed.isEmpty else {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "生成 7 天周报失败" : "report failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(trimmed, forType: .string)
            self.viewModel.copiedReport = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
                self?.viewModel.copiedReport = false
            }
        }
    }

    func loadInlineDevices() {
        activeDevicesGeneration += 1
        let gen = activeDevicesGeneration
        viewModel.devicesLoading = true
        viewModel.devicesError = nil
        runDitingCapture(["devices", "list", "--json"], timeout: 12.0) { [weak self] code, out, err in
            guard let self, self.activeDevicesGeneration == gen else { return }
            self.viewModel.devicesLoading = false
            if code == 0,
               let data = out.data(using: .utf8),
               let parsed = DeviceReviewItem.parseResponse(data) {
                self.viewModel.devicesItems = parsed.items
                self.viewModel.devicesError = nil
                return
            }
            let fb = self.viewModel.zh ? "加载设备列表失败" : "devices list failed"
            self.viewModel.devicesError = self.parseCLIError(err, fallback: fb)
        }
    }

    func mutateDeviceTrust(target: String, action: String) {
        guard ["trust", "flag", "reset"].contains(action) else { return }
        viewModel.devicesMutatingKey = target
        viewModel.inlineNotice = nil
        runDitingCapture(["devices", action, target, "--json"], timeout: 12.0) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.devicesMutatingKey = nil
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "更新设备信任状态失败" : "device trust update failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            self.refreshState()
            if self.viewModel.devicesExpanded {
                self.loadInlineDevices()
            }
        }
    }

    func trustAllActiveDevices() {
        viewModel.devicesMutatingKey = "trust-active"
        viewModel.inlineNotice = nil
        runDitingCapture(["devices", "trust-active", "--json"], timeout: 12.0) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.devicesMutatingKey = nil
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "批量确认在线设备失败" : "trust-active failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            self.refreshState()
            if self.viewModel.devicesExpanded {
                self.loadInlineDevices()
            }
        }
    }

    func loadInlineHistory(since: String, category: String) {
        activeHistoryGeneration += 1
        let gen = activeHistoryGeneration
        viewModel.historyLoading = true
        viewModel.historyError = nil
        runDitingCapture(
            ["history", "--since", since, "--category", category, "--limit", "80", "--json"],
            timeout: 12.0
        ) { [weak self] code, out, err in
            guard let self, self.activeHistoryGeneration == gen else { return }
            self.viewModel.historyLoading = false
            if code == 0,
               let data = out.data(using: .utf8),
               let parsed = HistoryTimelineItem.parseResponse(data) {
                self.viewModel.historyItems = parsed.items
                self.viewModel.historyCounts = parsed.counts
                self.viewModel.historyError = nil
                return
            }
            let fb = self.viewModel.zh ? "加载历史日志失败" : "history query failed"
            self.viewModel.historyError = self.parseCLIError(err, fallback: fb)
        }
    }

    func copyHistoryMarkdown(since: String, category: String, search: String) {
        guard !isHistoryCopyBusy else { return }
        isHistoryCopyBusy = true
        var args = ["history", "--since", since, "--category", category, "--markdown"]
        let cleanSearch = search.trimmingCharacters(in: .whitespacesAndNewlines)
        if !cleanSearch.isEmpty {
            args += ["--search", cleanSearch]
        }
        runDitingCapture(args, timeout: 12.0) { [weak self] code, out, err in
            guard let self else { return }
            self.isHistoryCopyBusy = false
            let trimmed = out.trimmingCharacters(in: .whitespacesAndNewlines)
            guard code == 0, !trimmed.isEmpty else {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "复制历史日志失败" : "history export failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(trimmed, forType: .string)
            self.viewModel.copiedHistory = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
                self?.viewModel.copiedHistory = false
            }
        }
    }

    func openRouterAdmin(gatewayIP: String) {
        let trimmed = gatewayIP.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isPrivateRouterIPv4(trimmed),
              let url = URL(string: "http://\(trimmed)/") else {
            viewModel.inlineIsError = true
            viewModel.inlineNotice = viewModel.zh
                ? "仅支持打开内网私有网关地址"
                : "Router admin launch is restricted to private RFC 1918 gateways"
            return
        }
        _ = NSWorkspace.shared.open(url)
    }

    private func sweepStaleLaunchCommandScripts(in dir: URL, maxAgeSeconds: TimeInterval = 300) {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(
            at: dir,
            includingPropertiesForKeys: [.contentModificationDateKey],
            options: [.skipsHiddenFiles]
        ) else { return }
        let cutoff = Date().addingTimeInterval(-maxAgeSeconds)
        for url in entries where url.lastPathComponent.hasPrefix("launch-") && url.pathExtension == "command" {
            if let mtime = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate,
               mtime < cutoff {
                try? fm.removeItem(at: url)
            }
        }
    }

    /// Launch an interactive `diting` command in Terminal.app via a self-cleaning
    /// `0700` `.command` script — avoids AppleEvents Automation TCC prompts.
    @discardableResult
    func launchInTerminal(_ subargs: [String], holdOnExit: Bool) -> URL? {
        let zh = viewModel.zh || (detectHelperLang() == .zh)
        guard let cli = resolveDitingCLI() else {
            viewModel.inlineIsError = true
            viewModel.inlineNotice = zh ? "未找到 diting 命令行工具" : "diting CLI not found"
            return nil
        }
        let dir = ditingStateDirURL()
        try? FileManager.default.createDirectory(
            at: dir,
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: NSNumber(value: 0o700)]
        )
        try? FileManager.default.setAttributes(
            [.posixPermissions: NSNumber(value: 0o700)],
            ofItemAtPath: dir.path
        )
        sweepStaleLaunchCommandScripts(in: dir)
        let scriptURL = dir.appendingPathComponent("launch-\(UUID().uuidString).command")
        let script = buildTerminalLaunchScript(
            cliPath: cli,
            subargs: subargs,
            lang: zh ? "zh" : "en",
            holdOnExit: holdOnExit
        )
        guard let data = script.data(using: .utf8) else { return nil }
        guard FileManager.default.createFile(
            atPath: scriptURL.path,
            contents: data,
            attributes: [.posixPermissions: NSNumber(value: 0o700)]
        ) else { return nil }
        if !terminalOpener(scriptURL) {
            try? FileManager.default.removeItem(at: scriptURL)
            viewModel.inlineIsError = true
            viewModel.inlineNotice = zh ? "无法启动终端窗口" : "Failed to open Terminal"
            return nil
        }
        return scriptURL
    }

    @objc func handleToggleDaemon() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        let action = viewModel.snapshot.daemonRunning ? "stop" : "start"
        runDitingCapture(["daemon", action, "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh
                    ? (action == "stop" ? "停止后台守护进程失败" : "启动后台守护进程失败")
                    : "daemon \(action) failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
                self?.refreshState()
            }
        }
    }

    @objc func handleRestartDaemon() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        runDitingCapture(["daemon", "restart", "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh ? "重启后台守护进程失败" : "daemon restart failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
                self?.refreshState()
            }
        }
    }

    @objc func handleToggleLoginAgent() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        let isUninstalling = viewModel.snapshot.plistInstalled
        let args = isUninstalling
            ? ["daemon", "uninstall", "--keep-running", "--json"]
            : ["daemon", "install", "--json"]
        runDitingCapture(args) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh
                    ? (!isUninstalling ? "开启开机自启失败" : "关闭开机自启失败")
                    : "daemon \(isUninstalling ? "uninstall" : "install") failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { [weak self] in
                self?.refreshState()
            }
        }
    }

    private func runNotifyMutation(_ subargs: [String], fallbackErrorEN: String, fallbackErrorZH: String) {
        guard !isNotifyBusy else { return }
        isNotifyBusy = true
        viewModel.notifyBusy = true
        viewModel.inlineNotice = nil
        runDitingCapture(["notify"] + subargs + ["--json"], timeout: 10.0) { [weak self] code, _, err in
            guard let self else { return }
            self.isNotifyBusy = false
            self.viewModel.notifyBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(
                    err,
                    fallback: self.viewModel.zh ? fallbackErrorZH : fallbackErrorEN
                )
            }
            self.refreshState()
        }
    }

    func handleSetNotificationMode(_ mode: String) {
        guard ["off", "threats_only", "important", "all"].contains(mode) else { return }
        runNotifyMutation(
            ["mode", mode],
            fallbackErrorEN: "failed to update notification mode",
            fallbackErrorZH: "更新通知等级失败"
        )
    }

    func handleSnoozeNotifications(_ duration: String) {
        runNotifyMutation(
            ["snooze", duration],
            fallbackErrorEN: "failed to pause notifications",
            fallbackErrorZH: "暂停通知失败"
        )
    }

    func handleResumeNotifications() {
        runNotifyMutation(
            ["resume"],
            fallbackErrorEN: "failed to resume notifications",
            fallbackErrorZH: "恢复通知失败"
        )
    }

    func handleToggleDesktopBanners() {
        let next = viewModel.snapshot.notificationPrefs.desktopBanners ? "off" : "on"
        runNotifyMutation(
            ["desktop", next],
            fallbackErrorEN: "failed to toggle Mac banners",
            fallbackErrorZH: "切换 Mac 弹窗失败"
        )
    }

    func handleToggleMobilePush() {
        let next = viewModel.snapshot.notificationPrefs.mobilePush ? "off" : "on"
        runNotifyMutation(
            ["mobile", next],
            fallbackErrorEN: "failed to toggle phone push",
            fallbackErrorZH: "切换手机推送失败"
        )
    }

    @objc func handleToggleCamera() {
        guard !viewModel.cameraBusy else { return }
        viewModel.cameraBusy = true
        viewModel.inlineNotice = nil
        let next = viewModel.snapshot.cameraEnabled ? "off" : "on"
        let camTimeout: TimeInterval? = (next == "on") ? 45.0 : nil
        runDitingCapture(["companion", "camera", next, "--json"], timeout: camTimeout) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.cameraBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                let fb = self.viewModel.zh
                    ? (next == "on" ? "开启远程相机失败" : "关闭远程相机失败")
                    : "companion camera \(next) failed"
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: fb)
                return
            }
            self.refreshState()
            if next == "on" && !self.viewModel.snapshot.daemonRunning {
                self.viewModel.inlineIsError = false
                self.viewModel.inlineNotice = self.viewModel.zh
                    ? "已开启相机授权 — 请启动后台守护进程以响应手机远程连接"
                    : "Camera enabled — start the background daemon so your phone can connect"
            }
        }
    }

    @objc func handleOpenTUI() {
        _ = launchInTerminal([], holdOnExit: false)
    }

    @objc private func handleContextMenuCheckup() {
        popUpMenu()
        runInlineCheckup()
    }

    @objc private func handleContextMenuDevices() {
        popUpMenu()
        viewModel.toggleDevicesDrawer(filter: .unconfirmed)
    }

    @objc private func handleContextMenuHistory() {
        popUpMenu()
        viewModel.toggleHistoryDrawer()
    }

    @objc private func handleOpenPermissions() {
        onOpenSetup()
    }

    @objc private func handleQuit() {
        NSApp.terminate(nil)
    }
}

final class DesktopAppDelegate: NSObject, NSApplicationDelegate, CLLocationManagerDelegate, UNUserNotificationCenterDelegate {
    private let forceSetup: Bool
    private let lockFD: Int32
    private(set) var menuBar: MenuBarController?
    private let onboarding = HelperAppDelegate()
    // Keep CLLocationManager alive for the lifetime of the Menu Bar process so
    // macOS 14.4+/26 treats `diting.app` as an active registered CoreLocation
    // consumer and returns unredacted CoreWLAN `ssid()` / `bssid()` in <1ms.
    private var locationProbe: CLLocationManager?
    private var didSettleInitialLocation = false
    private(set) var pendingNotificationUserInfo: [AnyHashable: Any]?

    init(forceSetup: Bool, lockFD: Int32) {
        self.forceSetup = forceSetup
        self.lockFD = lockFD
        super.init()
        onboarding.terminateOnComplete = false
    }

    deinit {
        if lockFD >= 0 {
            close(lockFD)
        }
    }

    func attachMenuBarForTesting(_ controller: MenuBarController) {
        self.menuBar = controller
        flushPendingNotificationIfNeeded()
    }

    func handleNotificationUserInfo(_ userInfo: [AnyHashable: Any]) {
        if let menuBar {
            menuBar.routeNotificationClick(userInfo: userInfo)
        } else {
            pendingNotificationUserInfo = userInfo
        }
    }

    private func flushPendingNotificationIfNeeded() {
        guard let pending = pendingNotificationUserInfo, let menuBar else { return }
        pendingNotificationUserInfo = nil
        menuBar.routeNotificationClick(userInfo: pending)
    }

    func applicationWillFinishLaunching(_ notification: Notification) {
        if Bundle.main.bundleURL.pathExtension == "app", Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().delegate = self
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        if Bundle.main.bundleURL.pathExtension == "app", Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().delegate = self
        }
        if CLLocationManager.locationServicesEnabled() {
            let mgr = CLLocationManager()
            mgr.delegate = self
            locationProbe = mgr
        }

        menuBar = MenuBarController(onOpenSetup: { [weak self] in
            self?.showSetupWindow()
        })
        flushPendingNotificationIfNeeded()

        DistributedNotificationCenter.default().addObserver(
            self,
            selector: #selector(handleOpenSetupNotification(_:)),
            name: kOpenSetupNotification,
            object: nil
        )

        if forceSetup || CBManager.authorization == .notDetermined {
            showSetupWindow()
        } else if CLLocationManager.locationServicesEnabled() {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                guard let self = self, !self.didSettleInitialLocation else { return }
                self.didSettleInitialLocation = true
                let status = self.locationProbe?.authorizationStatus ?? .authorizedAlways
                if status == .notDetermined {
                    self.showSetupWindow()
                }
            }
        }
    }

    private func handleLocationAuthorization(_ manager: CLLocationManager, status: CLAuthorizationStatus) {
        guard status != .notDetermined else { return }
        didSettleInitialLocation = true
        if status == .authorizedAlways || status == .authorized {
            // Brief start/stop completes `locationd` consumer registration without
            // leaving continuous GPS polling active, unlocking in-process CoreWLAN SSID.
            manager.startUpdatingLocation()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak self] in
                manager.stopUpdatingLocation()
                self?.menuBar?.refreshNow()
            }
        }
        menuBar?.refreshNow()
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        handleLocationAuthorization(manager, status: manager.authorizationStatus)
    }

    func locationManager(_ manager: CLLocationManager, didChangeAuthorization status: CLAuthorizationStatus) {
        handleLocationAuthorization(manager, status: status)
    }

    @objc private func handleOpenSetupNotification(_ note: Notification) {
        DispatchQueue.main.async { [weak self] in
            self?.showSetupWindow()
        }
    }

    func showSetupWindow() {
        onboarding.presentOnboardingWindow()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if onboarding.hasVisibleWindow {
            onboarding.presentOnboardingWindow()
        } else {
            menuBar?.popUpMenu()
        }
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let info = response.notification.request.content.userInfo
        if Thread.isMainThread {
            handleNotificationUserInfo(info)
        } else {
            DispatchQueue.main.async { [weak self] in
                self?.handleNotificationUserInfo(info)
            }
        }
        completionHandler()
    }
}
