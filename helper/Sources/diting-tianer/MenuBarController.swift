// Unified macOS Menu Bar app controller (`diting.app`).
//
// Hosts:
// - Single-instance advisory lock (`~/.diting/menubar.lock`) isolated from
//   short-lived CLI LaunchServices invocations (`scan`, `notify`, `associate`)
// - `NSStatusItem` (`autosaveName = "diting.statusItem"`) with Retina-aligned
//   `25x18 pt` (`2.5 pt` per 8-unit cell) canonical pixel-beast mark + semantic
//   live health indicator dot
// - Non-animated SwiftUI `NSPopover` (`MenuBarPopoverView`) on left-click with
//   native inline `CIQRCodeGenerator` phone pairing, 7-day network stability &
//   newcomer dwell summary, daemon controls, and right-click context `NSMenu`

import Cocoa
import CoreBluetooth
import CoreLocation
import Darwin
import Foundation
import SwiftUI

let kOpenSetupNotification = Notification.Name("dev.ccy.diting.openSetup")

func ditingStateDirURL() -> URL {
    if let raw = ProcessInfo.processInfo.environment["DITING_STATE_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !raw.isEmpty {
        return URL(fileURLWithPath: (raw as NSString).expandingTildeInPath, isDirectory: true)
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".diting", isDirectory: true)
}

func ditingCompanionCandidateURLs() -> [URL] {
    let env = ProcessInfo.processInfo.environment
    var urls: [URL] = []
    if let explicit = env["DITING_COMPANION_STATE"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !explicit.isEmpty {
        urls.append(URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath))
    }
    if let cfgDir = env["DITING_CONFIG_DIR"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !cfgDir.isEmpty {
        urls.append(
            URL(fileURLWithPath: (cfgDir as NSString).expandingTildeInPath, isDirectory: true)
                .appendingPathComponent("diting-companion.json")
        )
    } else if let xdg = env["XDG_CONFIG_HOME"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !xdg.isEmpty {
        urls.append(
            URL(fileURLWithPath: (xdg as NSString).expandingTildeInPath, isDirectory: true)
                .appendingPathComponent("diting/diting-companion.json")
        )
    }
    let home = FileManager.default.homeDirectoryForCurrentUser
    urls.append(home.appendingPathComponent(".config/diting/diting-companion.json"))
    urls.append(ditingStateDirURL().appendingPathComponent("companion.json"))
    return urls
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

enum StatusBarDotState {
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

        // Canonical geometry from `docs/design/diting-design/assets/logo-mark.svg`
        svgRect(16, 0, 8, 16).fill()
        svgRect(0, 16, 64, 8).fill()
        svgRect(0, 24, 72, 8).fill()
        svgRect(0, 32, 72, 8).fill()
        svgRect(8, 40, 16, 8).fill()
        svgRect(48, 40, 16, 8).fill()
        svgRect(0, 50, 72, 2).fill()

        // Eye cutout at (8, 24, 8, 8) isolated inside the transparency layer
        ctx.saveGState()
        ctx.setBlendMode(.clear)
        ctx.fill(svgRect(8, 24, 8, 8))
        ctx.restoreGState()

        // Semantic status dot at upper-right corner (flipped coordinates: y=1 is top)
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

private func dotStateForSnapshot(_ snap: MenuSnapshot) -> StatusBarDotState {
    guard snap.daemonRunning else { return .off }
    if !snap.isAssociated { return .alert }
    if let loss = snap.wanLossPct, loss >= 20.0 { return .alert }
    if snap.isSSIDRedacted { return .warning }
    if let unconf = snap.weekly?.unconfirmedLanCount, unconf > 0 { return .warning }
    return .healthy
}

func readLiveMenuSnapshot() -> MenuSnapshot {
    var snap = MenuSnapshot()
    let dir = ditingStateDirURL()
    snap.plistInstalled = FileManager.default.fileExists(atPath: launchAgentPlistURL().path)
    snap.version = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? ""

    // Verify live daemon PID against daemon.lock so crashed daemons never show running.
    // Do NOT accept `errno == EPERM`: `diting daemon` runs under the current UID, so
    // `EPERM` means the PID was recycled by another user (e.g. root) after crash/reboot.
    let lockURL = dir.appendingPathComponent("daemon.lock")
    if let data = try? Data(contentsOf: lockURL),
       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let pid = obj["pid"] as? Int, pid > 0 {
        if kill(pid_t(pid), 0) == 0 {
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
    }

    // Only populate live radio/inventory telemetry when `diting daemon` is actively
    // running so stopping the daemon never leaves frozen Wi-Fi/LAN/BLE rows on screen.
    if snap.daemonRunning {
        if let obj = statusObj, (obj["running"] as? Bool) != false {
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
        }
    }

    // Read diting-companion.json directly as the single ground truth for pairing & camera
    // state so `diting companion unpair` while the daemon is stopped reflects immediately.
    snap.companionPaired = false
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

private func shellSingleQuote(_ s: String) -> String {
    "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'"
}

final class MenuBarController: NSObject, NSMenuDelegate {
    private let statusItem: NSStatusItem
    private let popover = NSPopover()
    private let contextMenu = NSMenu()
    private let viewModel = MenuBarViewModel()
    private let onOpenSetup: () -> Void
    private let bgQueue = DispatchQueue(label: "dev.ccy.diting.menubar.cli", qos: .userInitiated)
    private var refreshTimer: Timer?
    private var systemSleeping = false

    init(onOpenSetup: @escaping () -> Void) {
        self.onOpenSetup = onOpenSetup
        self.statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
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
        // avoids AppKit mid-transition clipping when the inline QR drawer expands.
        popover.animates = false
        popover.behavior = .transient
        let host = NSHostingController(rootView: MenuBarPopoverView(vm: viewModel))
        host.sizingOptions = [.preferredContentSize]
        popover.contentViewController = host

        wireViewModelCallbacks()
        refreshState()
        startRefreshTimer()
        observeSystemSleep()
    }

    deinit {
        refreshTimer?.invalidate()
        NSWorkspace.shared.notificationCenter.removeObserver(self)
    }

    func popUpMenu() {
        if !popover.isShown {
            togglePopover()
        }
    }

    func menuWillOpen(_ menu: NSMenu) {
        rebuildContextMenu()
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
        let snap = readLiveMenuSnapshot()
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

    // MARK: - Live Refresh & Sleep Hygiene

    private func startRefreshTimer() {
        refreshTimer?.invalidate()
        guard !systemSleeping else { return }
        refreshTimer = Timer.scheduledTimer(withTimeInterval: 5.0, repeats: true) { [weak self] _ in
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
        let snap = readLiveMenuSnapshot()
        let cliOK = resolveDitingCLI() != nil
        viewModel.applySnapshot(snap, cliAvailable: cliOK)
        updateStatusBarIcon(snap)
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
        if snap.daemonRunning {
            let ssid = snap.ssid ?? (zh ? "已连接" : "associated")
            let rssiPart = snap.rssiDbm.map { " · \($0) dBm" } ?? ""
            btn.toolTip = "diting · \(ssid)\(rssiPart)"
        } else {
            btn.toolTip = zh ? "谛听 (diting) · 守护进程未运行" : "diting · daemon stopped"
        }
    }

    // MARK: - ViewModel Action Wiring

    private func wireViewModelCallbacks() {
        viewModel.onToggleDaemon = { [weak self] in self?.handleToggleDaemon() }
        viewModel.onRestartDaemon = { [weak self] in self?.handleRestartDaemon() }
        viewModel.onToggleLoginItem = { [weak self] in self?.handleToggleLoginAgent() }
        viewModel.onMintOrRotatePairing = { [weak self] in self?.mintOrRotatePairing() }
        viewModel.onUnpair = { [weak self] in self?.unpairCompanion() }
        viewModel.onToggleCamera = { [weak self] in self?.handleToggleCamera() }
        viewModel.onCopyWeeklyReport = { [weak self] in self?.copyWeeklyReportMarkdown() }
        viewModel.onOpenTUI = { [weak self] in
            self?.popover.performClose(nil)
            self?.handleOpenTUI()
        }
        viewModel.onRunCheckup = { [weak self] in
            self?.popover.performClose(nil)
            self?.handleRunCheckup()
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
        completion: @escaping (_ status: Int32, _ stdout: String, _ stderr: String) -> Void
    ) {
        guard let cli = resolveDitingCLI() else {
            DispatchQueue.main.async {
                completion(127, "", "diting CLI not found")
            }
            return
        }
        let lang = detectHelperLang() == .zh ? "zh" : "en"
        bgQueue.async {
            let task = Process()
            task.executableURL = URL(fileURLWithPath: cli)
            task.arguments = subargs
            var env = ProcessInfo.processInfo.environment
            env["DITING_LANG"] = lang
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
            let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
            let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            let outStr = String(data: outData, encoding: .utf8) ?? ""
            let errStr = String(data: errData, encoding: .utf8) ?? ""
            DispatchQueue.main.async {
                completion(task.terminationStatus, outStr, errStr)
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

    private func mintOrRotatePairing() {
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
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "companion pair failed")
                return
            }
            self.refreshState()
            self.viewModel.handleMintedPairing(qrURI: qrURI, channel: chan, relayURL: relay)
        }
    }

    private func unpairCompanion() {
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
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "companion unpair failed")
                return
            }
            self.viewModel.pairingExpanded = false
            self.refreshState()
        }
    }

    private func copyWeeklyReportMarkdown() {
        runDitingCapture(["report", "--markdown"]) { [weak self] code, out, err in
            guard let self else { return }
            let trimmed = out.trimmingCharacters(in: .whitespacesAndNewlines)
            guard code == 0, !trimmed.isEmpty else {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "report failed")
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

    /// Launch an interactive `diting` command in Terminal.app via a self-cleaning
    /// `0700` `.command` script — avoids AppleEvents Automation TCC prompts.
    private func launchInTerminal(_ subargs: [String], holdOnExit: Bool) {
        guard let cli = resolveDitingCLI() else { return }
        let zh = detectHelperLang() == .zh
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
        let scriptURL = dir.appendingPathComponent("launch-\(UUID().uuidString).command")
        let langVal = zh ? "zh" : "en"
        let cmdLine = ([cli] + subargs).map(shellSingleQuote).joined(separator: " ")
        var script = "#!/bin/sh\nrm -f \"$0\"\nclear\nexport DITING_LANG=\(langVal)\n"
        if holdOnExit {
            let prompt = zh ? "[按回车键关闭窗口]" : "[Press Return to close]"
            script += "\(cmdLine)\nprintf '\\n\(prompt)\\n'\nread -r _\n"
        } else {
            script += "exec \(cmdLine)\n"
        }
        guard let data = script.data(using: .utf8) else { return }
        guard FileManager.default.createFile(
            atPath: scriptURL.path,
            contents: data,
            attributes: [.posixPermissions: NSNumber(value: 0o700)]
        ) else { return }
        let openTask = Process()
        openTask.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        openTask.arguments = ["-a", "Terminal", scriptURL.path]
        do {
            try openTask.run()
            openTask.waitUntilExit()
            if openTask.terminationStatus != 0 {
                try? FileManager.default.removeItem(at: scriptURL)
            }
        } catch {
            try? FileManager.default.removeItem(at: scriptURL)
        }
    }

    @objc private func handleToggleDaemon() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        let action = viewModel.snapshot.daemonRunning ? "stop" : "start"
        runDitingCapture(["daemon", action, "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "daemon \(action) failed")
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self] in
                self?.refreshState()
            }
        }
    }

    @objc private func handleRestartDaemon() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        runDitingCapture(["daemon", "restart", "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "daemon restart failed")
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self] in
                self?.refreshState()
            }
        }
    }

    @objc private func handleToggleLoginAgent() {
        guard !viewModel.daemonBusy else { return }
        viewModel.daemonBusy = true
        viewModel.inlineNotice = nil
        let action = viewModel.snapshot.plistInstalled ? "uninstall" : "install"
        runDitingCapture(["daemon", action, "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.daemonBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "daemon \(action) failed")
            }
            self.refreshState()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                self?.refreshState()
            }
        }
    }

    @objc private func handleToggleCamera() {
        guard !viewModel.cameraBusy else { return }
        viewModel.cameraBusy = true
        viewModel.inlineNotice = nil
        let next = viewModel.snapshot.cameraEnabled ? "off" : "on"
        runDitingCapture(["companion", "camera", next, "--json"]) { [weak self] code, _, err in
            guard let self else { return }
            self.viewModel.cameraBusy = false
            if code != 0 {
                self.viewModel.inlineIsError = true
                self.viewModel.inlineNotice = self.parseCLIError(err, fallback: "companion camera \(next) failed")
            }
            self.refreshState()
        }
    }

    @objc private func handleOpenTUI() {
        launchInTerminal([], holdOnExit: false)
    }

    @objc private func handleRunCheckup() {
        launchInTerminal(["checkup"], holdOnExit: true)
    }

    @objc private func handleOpenPermissions() {
        onOpenSetup()
    }

    @objc private func handleQuit() {
        NSApp.terminate(nil)
    }
}

final class DesktopAppDelegate: NSObject, NSApplicationDelegate, CLLocationManagerDelegate {
    private let forceSetup: Bool
    private let lockFD: Int32
    private var menuBar: MenuBarController?
    private let onboarding = HelperAppDelegate()
    private var quietLocationProbe: CLLocationManager?
    private var didCheckInitialLocation = false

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

    func applicationDidFinishLaunching(_ notification: Notification) {
        menuBar = MenuBarController(onOpenSetup: { [weak self] in
            self?.showSetupWindow()
        })

        DistributedNotificationCenter.default().addObserver(
            self,
            selector: #selector(handleOpenSetupNotification(_:)),
            name: kOpenSetupNotification,
            object: nil
        )

        if forceSetup || CBManager.authorization == .notDetermined {
            showSetupWindow()
        } else if CLLocationManager.locationServicesEnabled() {
            let mgr = CLLocationManager()
            mgr.delegate = self
            quietLocationProbe = mgr
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                guard let self = self, !self.didCheckInitialLocation else { return }
                self.didCheckInitialLocation = true
                let status = self.quietLocationProbe?.authorizationStatus ?? .authorizedAlways
                self.quietLocationProbe = nil
                if status == .notDetermined {
                    self.showSetupWindow()
                }
            }
        }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        guard status != .notDetermined else { return }
        didCheckInitialLocation = true
        quietLocationProbe = nil
    }

    func locationManager(_ manager: CLLocationManager, didChangeAuthorization status: CLAuthorizationStatus) {
        guard status != .notDetermined else { return }
        didCheckInitialLocation = true
        quietLocationProbe = nil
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
}
