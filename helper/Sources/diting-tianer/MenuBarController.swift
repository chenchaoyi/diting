// Unified macOS Menu Bar app controller (`diting.app`).
//
// Hosts:
// - Single-instance advisory lock (`~/.diting/menubar.lock`) isolated from
//   short-lived CLI LaunchServices invocations (`scan`, `notify`, `associate`)
// - `NSStatusItem` with template pixel-beast icon (from `assets/logo-mark.svg`)
// - Zero-polling `NSMenu` refreshed on `menuWillOpen` from
//   `~/.diting/daemon-status.json`, `~/.diting/daemon.lock`, and
//   `~/.diting/companion.json`
// - Daemon start/stop/restart/login-item actions, Remote Camera toggle,
//   Terminal launchers (TUI / Checkup / Companion), and TCC setup window

import Cocoa
import CoreBluetooth
import CoreLocation
import Darwin
import Foundation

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

/// Build an 18x18 pt monochrome template image matching `assets/logo-mark.svg`
/// (`viewBox="0 0 72 56"` -> 2pt per 8-unit SVG cell = 18x14pt centered).
private func makeDitingTemplateIcon() -> NSImage {
    let size = NSSize(width: 18, height: 18)
    let img = NSImage(size: size, flipped: true) { _ in
        let ox: CGFloat = 0.0
        let oy: CGFloat = 2.0
        let scale: CGFloat = 18.0 / 72.0  // 0.25 pt per SVG unit

        func svgRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
            NSRect(x: ox + x * scale, y: oy + y * scale, width: w * scale, height: h * scale)
        }

        NSColor.black.setFill()
        // Horn + head + body + legs + baseline from canonical logo-mark.svg
        svgRect(16, 0, 8, 16).fill()
        svgRect(0, 16, 64, 8).fill()
        svgRect(0, 24, 72, 8).fill()
        svgRect(0, 32, 72, 8).fill()
        svgRect(8, 40, 16, 8).fill()
        svgRect(48, 40, 16, 8).fill()
        svgRect(0, 50, 72, 2).fill()

        // Eye cutout at (8, 24, 8, 8)
        NSGraphicsContext.current?.cgContext.clear(svgRect(8, 24, 8, 8))
        return true
    }
    img.isTemplate = true
    return img
}

private struct MenuSnapshot {
    var daemonRunning: Bool = false
    var daemonPid: Int? = nil
    var plistInstalled: Bool = false
    var linkState: String? = nil
    var ssid: String? = nil
    var rssiDbm: Int? = nil
    var gatewayRttMs: Double? = nil
    var lanCount: Int = 0
    var bleCount: Int = 0
    var scene: String? = nil
    var companionPaired: Bool = false
    var cameraEnabled: Bool = false
}

private func readLiveMenuSnapshot() -> MenuSnapshot {
    var snap = MenuSnapshot()
    let dir = ditingStateDirURL()
    snap.plistInstalled = FileManager.default.fileExists(atPath: launchAgentPlistURL().path)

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

    // Only populate live radio/inventory telemetry when `diting daemon` is actively
    // running so stopping the daemon never leaves frozen Wi-Fi/LAN/BLE rows on screen.
    if snap.daemonRunning {
        let statusURL = dir.appendingPathComponent("daemon-status.json")
        if let data = try? Data(contentsOf: statusURL),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           (obj["running"] as? Bool) != false {
            if let ls = obj["link_state"] as? String, !ls.isEmpty { snap.linkState = ls }
            if let s = obj["ssid"] as? String, !s.isEmpty { snap.ssid = s }
            if let r = obj["rssi_dbm"] as? Int { snap.rssiDbm = r }
            if let g = obj["gateway_rtt_ms"] as? Double { snap.gatewayRttMs = g }
            else if let gi = obj["gateway_rtt_ms"] as? Int { snap.gatewayRttMs = Double(gi) }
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
                break
            }
        }
    }

    return snap
}

/// Locate the `diting` CLI executable across dev checkouts and user installs.
private func resolveDitingCLI() -> String? {
    let fm = FileManager.default
    if let override = ProcessInfo.processInfo.environment["DITING_CLI_BIN"],
       fm.isExecutableFile(atPath: override) {
        return override
    }
    // Check sibling repo `.venv/bin/diting` or release prefix `bin/diting` / `libexec/diting/diting`.
    let bundleParent = Bundle.main.bundleURL
        .deletingLastPathComponent()
        .deletingLastPathComponent()
    let repoVenv = bundleParent.appendingPathComponent(".venv/bin/diting").path
    let prefixBin = bundleParent.appendingPathComponent("bin/diting").path
    let prefixLibexec = bundleParent.appendingPathComponent("libexec/diting/diting").path
    let home = fm.homeDirectoryForCurrentUser.path
    let candidates = [
        repoVenv,
        prefixBin,
        prefixLibexec,
        "\(home)/.local/bin/diting",
        "\(home)/.local/share/diting/libexec/diting/diting",
        "/opt/homebrew/bin/diting",
        "/usr/local/bin/diting",
    ]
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
    private let menu = NSMenu()
    private let onOpenSetup: () -> Void
    private var latestSnapshot = MenuSnapshot()

    init(onOpenSetup: @escaping () -> Void) {
        self.onOpenSetup = onOpenSetup
        self.statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        super.init()
        if let btn = statusItem.button {
            btn.image = makeDitingTemplateIcon()
            btn.toolTip = detectHelperLang() == .zh ? "谛听 (diting)" : "diting"
        }
        menu.autoenablesItems = false
        menu.delegate = self
        statusItem.menu = menu
        rebuildMenu()
    }

    func popUpMenu() {
        statusItem.button?.performClick(nil)
    }

    func menuWillOpen(_ menu: NSMenu) {
        rebuildMenu()
    }

    private func rebuildMenu() {
        let zh = detectHelperLang() == .zh
        let snap = readLiveMenuSnapshot()
        latestSnapshot = snap
        menu.removeAllItems()

        // 1. Header & live telemetry summary
        let headerText: String
        if snap.daemonRunning {
            let pidSuffix = snap.daemonPid.map { " (pid \($0))" } ?? ""
            headerText = zh
                ? "diting · 守护进程运行中\(pidSuffix)"
                : "diting · daemon running\(pidSuffix)"
        } else {
            headerText = zh
                ? "diting · 守护进程未运行"
                : "diting · daemon stopped"
        }
        menu.addItem(disabledItem(headerText, bold: true))

        let isAssociated = snap.ssid != nil
            || snap.linkState == "associated"
            || snap.rssiDbm != nil
        if isAssociated {
            let ssidLabel = snap.ssid
                ?? (zh ? "（名称受定位权限保护）" : "(SSID hidden)")
            var parts = ["Wi-Fi: \(ssidLabel)"]
            if let rssi = snap.rssiDbm { parts.append("\(rssi) dBm") }
            if let rtt = snap.gatewayRttMs {
                parts.append(String(format: "GW %.1f ms", rtt))
            }
            menu.addItem(disabledItem(parts.joined(separator: " · ")))
        } else if snap.daemonRunning {
            menu.addItem(disabledItem(zh ? "Wi-Fi：（未连接）" : "Wi-Fi: (not associated)"))
        }

        if snap.daemonRunning || snap.lanCount > 0 || snap.bleCount > 0 {
            let invLine: String
            if zh {
                let sc = snap.scene.map { " · 场景 \($0)" } ?? ""
                invLine = "局域网 \(snap.lanCount) 台 · 蓝牙 \(snap.bleCount) 个\(sc)"
            } else {
                let sc = snap.scene.map { " · scene \($0)" } ?? ""
                invLine = "LAN \(snap.lanCount) · BLE \(snap.bleCount)\(sc)"
            }
            menu.addItem(disabledItem(invLine))
        }

        menu.addItem(.separator())

        // 2. Daemon lifecycle controls
        let cliAvailable = resolveDitingCLI() != nil
        let toggleTitle = snap.daemonRunning
            ? (zh ? "停止守护进程" : "Stop Daemon")
            : (zh ? "启动守护进程" : "Start Daemon")
        let toggleItem = actionItem(toggleTitle, action: #selector(handleToggleDaemon))
        toggleItem.isEnabled = cliAvailable
        menu.addItem(toggleItem)

        let restartItem = actionItem(
            zh ? "重启守护进程" : "Restart Daemon",
            action: #selector(handleRestartDaemon)
        )
        restartItem.isEnabled = cliAvailable && snap.daemonRunning
        menu.addItem(restartItem)

        let loginItem = actionItem(
            zh ? "开机自启守护进程" : "Start Daemon at Login",
            action: #selector(handleToggleLoginAgent)
        )
        loginItem.state = snap.plistInstalled ? .on : .off
        loginItem.isEnabled = cliAvailable
        menu.addItem(loginItem)

        menu.addItem(.separator())

        // 3. Mobile Companion controls
        let compStatus = snap.companionPaired
            ? (zh ? "手机协同：已配对" : "Mobile Companion: paired")
            : (zh ? "手机协同：未配对" : "Mobile Companion: not paired")
        menu.addItem(disabledItem(compStatus))

        let camItem = actionItem(
            zh ? "允许远程摄像头" : "Allow Remote Camera",
            action: #selector(handleToggleCamera)
        )
        camItem.state = (snap.companionPaired && snap.cameraEnabled) ? .on : .off
        camItem.isEnabled = cliAvailable && snap.companionPaired
        menu.addItem(camItem)

        let compTermTitle = snap.companionPaired
            ? (zh ? "查看手机协同状态…" : "Companion Status in Terminal…")
            : (zh ? "配对手机端…" : "Pair Mobile Companion…")
        let compTermItem = actionItem(compTermTitle, action: #selector(handleOpenCompanionTerminal))
        compTermItem.isEnabled = cliAvailable
        menu.addItem(compTermItem)

        menu.addItem(.separator())

        // 4. Interactive terminal tools
        let tuiItem = actionItem(
            zh ? "在终端打开 TUI 面板…" : "Open TUI in Terminal…",
            action: #selector(handleOpenTUI),
            keyEquivalent: "t"
        )
        tuiItem.isEnabled = cliAvailable
        menu.addItem(tuiItem)

        let checkupItem = actionItem(
            zh ? "运行网络与隐私体检…" : "Run Security & Network Checkup…",
            action: #selector(handleRunCheckup)
        )
        checkupItem.isEnabled = cliAvailable
        menu.addItem(checkupItem)

        menu.addItem(.separator())

        // 5. Permissions & Quit
        menu.addItem(actionItem(
            zh ? "权限设置…" : "Permissions Setup…",
            action: #selector(handleOpenPermissions)
        ))
        menu.addItem(actionItem(
            zh ? "退出菜单栏" : "Quit diting Menu Bar",
            action: #selector(handleQuit),
            keyEquivalent: "q"
        ))
    }

    private func disabledItem(_ title: String, bold: Bool = false) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        if bold {
            item.attributedTitle = NSAttributedString(
                string: title,
                attributes: [
                    .font: NSFont.menuFont(ofSize: 0),
                    .foregroundColor: NSColor.labelColor,
                ]
            )
        }
        return item
    }

    private func actionItem(
        _ title: String,
        action: Selector,
        keyEquivalent: String = ""
    ) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: keyEquivalent)
        item.target = self
        return item
    }

    private let bgQueue = DispatchQueue(label: "dev.ccy.diting.menubar.cli", qos: .userInitiated)

    private func runDitingBackground(_ subargs: [String]) {
        guard let cli = resolveDitingCLI() else { return }
        let lang = detectHelperLang() == .zh ? "zh" : "en"
        bgQueue.async {
            let task = Process()
            task.executableURL = URL(fileURLWithPath: cli)
            task.arguments = subargs
            var env = ProcessInfo.processInfo.environment
            env["DITING_LANG"] = lang
            task.environment = env
            let errPipe = Pipe()
            task.standardOutput = FileHandle.nullDevice
            task.standardError = errPipe
            do {
                try task.run()
            } catch {
                return
            }
            let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            if task.terminationStatus != 0 {
                let msg = String(data: errData, encoding: .utf8)?
                    .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                DispatchQueue.main.async {
                    let alert = NSAlert()
                    alert.alertStyle = .warning
                    alert.messageText = lang == "zh" ? "diting 操作未完成" : "diting action failed"
                    alert.informativeText = msg.isEmpty
                        ? "diting \(subargs.joined(separator: " ")) (exit \(task.terminationStatus))"
                        : msg
                    alert.runModal()
                }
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
        let langPrefix = "DITING_LANG=\(zh ? "zh" : "en") "
        let cmdLine = langPrefix + ([cli] + subargs).map(shellSingleQuote).joined(separator: " ")
        var script = "#!/bin/sh\nrm -f \"$0\"\nclear\n"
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
        runDitingBackground(["daemon", latestSnapshot.daemonRunning ? "stop" : "start"])
    }

    @objc private func handleRestartDaemon() {
        runDitingBackground(["daemon", "restart"])
    }

    @objc private func handleToggleLoginAgent() {
        runDitingBackground(["daemon", latestSnapshot.plistInstalled ? "uninstall" : "install"])
    }

    @objc private func handleToggleCamera() {
        let next = latestSnapshot.cameraEnabled ? "off" : "on"
        runDitingBackground(["companion", "camera", next])
    }

    @objc private func handleOpenCompanionTerminal() {
        if latestSnapshot.companionPaired {
            launchInTerminal(["companion", "status"], holdOnExit: true)
        } else {
            launchInTerminal(["companion", "pair"], holdOnExit: true)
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
            // Read settled Location TCC status without prompting; only auto-open
            // onboarding if Location is genuinely still `.notDetermined`.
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
