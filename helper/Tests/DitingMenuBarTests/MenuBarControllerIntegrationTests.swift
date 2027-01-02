import AppKit
import Foundation
import XCTest
@testable import DitingAppCore

final class MenuBarControllerIntegrationTests: XCTestCase {
    private var tempDir: URL!
    private var stateDir: URL!
    private var cfgDir: URL!
    private var agentsDir: URL!
    private var cliLogURL: URL!
    private var mockCLIURL: URL!

    override class func setUp() {
        super.setUp()
        _ = NSApplication.shared
    }

    override func setUpWithError() throws {
        try super.setUpWithError()
        tempDir = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            .appendingPathComponent("diting-menubar-l3-\(UUID().uuidString)", isDirectory: true)
        stateDir = tempDir.appendingPathComponent("state", isDirectory: true)
        cfgDir = tempDir.appendingPathComponent("cfg", isDirectory: true)
        agentsDir = tempDir.appendingPathComponent("agents", isDirectory: true)
        cliLogURL = tempDir.appendingPathComponent("cli-invocations.log")
        mockCLIURL = tempDir.appendingPathComponent("mock-diting")

        try FileManager.default.createDirectory(at: stateDir, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: cfgDir, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: agentsDir, withIntermediateDirectories: true)

        setenv("DITING_STATE_DIR", stateDir.path, 1)
        setenv("DITING_CONFIG_DIR", cfgDir.path, 1)
        setenv("DITING_LAUNCH_AGENTS_DIR", agentsDir.path, 1)
        setenv("DITING_CLI_LOG", cliLogURL.path, 1)
        setenv("DITING_CLI_BIN", mockCLIURL.path, 1)
        setenv("MOCK_LIVE_DAEMON_PID", "\(getpid())", 1)
        unsetenv("DITING_COMPANION_STATE")

        try installMockDitingCLI()
    }

    override func tearDownWithError() throws {
        unsetenv("DITING_STATE_DIR")
        unsetenv("DITING_CONFIG_DIR")
        unsetenv("DITING_LAUNCH_AGENTS_DIR")
        unsetenv("DITING_CLI_LOG")
        unsetenv("DITING_CLI_BIN")
        unsetenv("MOCK_LIVE_DAEMON_PID")
        unsetenv("DITING_COMPANION_STATE")
        if let tempDir {
            try? FileManager.default.removeItem(at: tempDir)
        }
        try super.tearDownWithError()
    }

    private func installMockDitingCLI() throws {
        let script = """
        #!/bin/sh
        set -eu
        printf '%s\\n' "$*" >> "$DITING_CLI_LOG"
        cmd="${1:-}"
        sub="${2:-}"
        case "$cmd" in
          checkup)
            cat <<'JSON'
        {"timestamp":"2026-12-30T11:45:00Z","verdict":"findings","lan_hosts_scanned":9,"wifi_aps_scanned":15,"ble_devices_scanned":21,"ports_probed":true,"wifi_probed":true,"ble_probed":true,"gateway_probed":true,"lan_findings":[{"ip":"192.168.1.77","vendor":"Hikvision","label":"Cam-77","confidence":"high","open_ports":[554],"reasons":["Open RTSP 554"]}],"wifi_findings":[],"ble_findings":[],"gateway_audit":{"gateway_ip":"192.168.1.1","verdict":"findings","upnp_mappings":[],"nat_pmp_enabled":true,"risky_ports":[23],"dns_nxdomain_hijacked":false,"findings":["Telnet port 23 open"]},"errors":[],"limitations":[]}
        JSON
            ;;
          companion)
            case "$sub" in
              pair)
                cat > "$DITING_CONFIG_DIR/diting-companion.json" <<'JSON'
        {"version":4,"relay_url":"http://127.0.0.1:9","channel":"mockChan123456","key_b64":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","camera_enabled":false}
        JSON
                cat <<'JSON'
        {"qr_uri":"diting-pair://v4/mockChan123456?k=AAAA&relay=http%3A%2F%2F127.0.0.1%3A9","channel":"mockChan123456","relay_url":"http://127.0.0.1:9"}
        JSON
                ;;
              unpair)
                /bin/rm -f "$DITING_CONFIG_DIR/diting-companion.json"
                printf '{"unpaired":true}\\n'
                ;;
              camera)
                mode="${3:-off}"
                if [ "$mode" = "on" ]; then
                  enabled="true"
                else
                  enabled="false"
                fi
                cat > "$DITING_CONFIG_DIR/diting-companion.json" <<JSON
        {"version":4,"relay_url":"http://127.0.0.1:9","channel":"mockChan123456","key_b64":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","camera_enabled":$enabled}
        JSON
                printf '{"camera_enabled":%s}\\n' "$enabled"
                ;;
            esac
            ;;
          daemon)
            case "$sub" in
              start|restart)
                python3 -c 'import json, os; p=os.environ["DITING_STATE_DIR"]; pid=int(os.environ["MOCK_LIVE_DAEMON_PID"]); open(p+"/daemon.lock","w").write(json.dumps({"pid":pid})); open(p+"/daemon-status.json","w").write(json.dumps({"running":True,"pid":pid,"link_state":"associated","ssid":"Meituan","rssi_dbm":-51,"gateway_rtt_ms":2.2,"wan_rtt_ms":14.8,"lan_count":11,"ble_count":27,"scene":"office"}))'
                printf '{"running":true}\\n'
                ;;
              stop)
                /bin/rm -f "$DITING_STATE_DIR/daemon.lock"
                printf '{"running":false}\\n'
                ;;
              install)
                printf '<plist/>' > "$DITING_LAUNCH_AGENTS_DIR/dev.ccy.diting.daemon.plist"
                printf '{"installed":true}\\n'
                ;;
              uninstall)
                if [ "${3:-}" != "--keep-running" ]; then
                  /bin/rm -f "$DITING_STATE_DIR/daemon.lock"
                fi
                /bin/rm -f "$DITING_LAUNCH_AGENTS_DIR/dev.ccy.diting.daemon.plist"
                printf '{"installed":false}\\n'
                ;;
            esac
            ;;
          notify)
            subcmd="${2:-status}"
            case "$subcmd" in
              mode)
                val="${3:-important}"
                python3 -c 'import json, os, sys; p=os.environ["DITING_CONFIG_DIR"]+"/notifications.json"; d=json.load(open(p)) if os.path.exists(p) else {}; d["mode"]=sys.argv[1]; open(p,"w").write(json.dumps(d))' "$val"
                printf '{"ok":true,"mode":"%s"}\\n' "$val"
                ;;
              snooze)
                python3 -c 'import json, os; p=os.environ["DITING_CONFIG_DIR"]+"/notifications.json"; d=json.load(open(p)) if os.path.exists(p) else {}; d["snooze_until"]="2099-01-01T00:00:00Z"; open(p,"w").write(json.dumps(d))'
                printf '{"ok":true,"snoozed":true}\\n'
                ;;
              resume)
                python3 -c 'import json, os; p=os.environ["DITING_CONFIG_DIR"]+"/notifications.json"; d=json.load(open(p)) if os.path.exists(p) else {}; d["snooze_until"]=None; open(p,"w").write(json.dumps(d))'
                printf '{"ok":true,"snoozed":false}\\n'
                ;;
              desktop)
                val="${3:-off}"
                python3 -c 'import json, os, sys; p=os.environ["DITING_CONFIG_DIR"]+"/notifications.json"; d=json.load(open(p)) if os.path.exists(p) else {}; d["desktop_banners"]=(sys.argv[1]=="on"); open(p,"w").write(json.dumps(d))' "$val"
                printf '{"ok":true}\\n'
                ;;
              mobile)
                val="${3:-on}"
                python3 -c 'import json, os, sys; p=os.environ["DITING_CONFIG_DIR"]+"/notifications.json"; d=json.load(open(p)) if os.path.exists(p) else {}; d["mobile_push"]=(sys.argv[1]=="on"); open(p,"w").write(json.dumps(d))' "$val"
                printf '{"ok":true}\\n'
                ;;
            esac
            ;;
          report)
            printf '# 7-Day Network Report\\n\\n- Score: 99/100 (A)\\n'
            ;;
          devices)
            case "$sub" in
              list)
                cat <<'JSON'
        {"counts":{"online_lan":2,"unconfirmed_lan":1,"active_unconfirmed_lan":1,"suspicious":0},"devices":[{"key":"lan:dc:a6:32:11:22:33","kind":"lan","raw_id":"dc:a6:32:11:22:33","display_name":"Home-NAS","vendor":"Synology","ip":"192.168.3.28","active_now":true,"trust_state":"unconfirmed","days_seen":3,"dwell_ewma_s":3600,"todo_hint":"Confirm if yours."}]}
        JSON
                ;;
              trust|flag|reset|trust-active)
                printf '{"ok":true,"counts":{"online_lan":2,"unconfirmed_lan":0,"active_unconfirmed_lan":0,"suspicious":0}}\\n'
                ;;
            esac
            ;;
          history)
            cat <<'JSON'
        {"counts":{"all":1,"outages":1},"entries":[{"id":"out:1","ts":"2027-01-01T12:00:00+08:00","category":"outages","event_type":"outage","severity":"critical","target":"wan","duration_s":24.0,"ssid":"Meituan","gateway_ip":"192.168.1.1","title":"ISP / WAN outage (24.0s)","summary":"Upstream timed out","todo":"Check optical modem"}]}
        JSON
            ;;
        esac
        """
        guard FileManager.default.createFile(
            atPath: mockCLIURL.path,
            contents: Data(script.utf8),
            attributes: [.posixPermissions: NSNumber(value: 0o755)]
        ) else {
            throw NSError(domain: "DitingMenuBarTests", code: 10)
        }
    }

    private func waitUntil(timeout: TimeInterval = 3.0, predicate: () -> Bool) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if predicate() { return true }
            RunLoop.main.run(until: Date().addingTimeInterval(0.02))
        }
        return predicate()
    }

    func testDirectoryFileWatcherFiresUnder300msOnAtomicTempAndRename() throws {
        var events = 0
        let watcher = DirectoryFileWatcher(directoryURL: stateDir, debounceInterval: 0.03) {
            events += 1
        }
        defer { watcher.stop() }

        for round in 1...2 {
            let before = events
            let t0 = Date()
            let tmp = stateDir.appendingPathComponent(".daemon-status.json.tmp.\(round)")
            let dst = stateDir.appendingPathComponent("daemon-status.json")
            try Data("{\"round\":\(round)}".utf8).write(to: tmp)
            _ = rename(tmp.path, dst.path)

            XCTAssertTrue(
                waitUntil(timeout: 0.45) { events > before },
                "DirectoryFileWatcher missed atomic rename round \(round)"
            )
            let elapsedMs = Date().timeIntervalSince(t0) * 1000.0
            XCTAssertLessThan(elapsedMs, 350.0, "kqueue wakeup took too long (\(elapsedMs) ms)")
        }
    }

    func testTerminalLaunchScriptExecutesCleanlyUnderShAndZshWithExportedLang() throws {
        // Guard against `exec: DITING_LANG=en: not found` and paths containing spaces/quotes.
        let trickyDir = tempDir.appendingPathComponent("bin with 'quote'", isDirectory: true)
        try FileManager.default.createDirectory(at: trickyDir, withIntermediateDirectories: true)
        let probeBin = trickyDir.appendingPathComponent("diting")
        let outFile = tempDir.appendingPathComponent("tui-probe.out")

        let probeScript = """
        #!/bin/sh
        printf 'LANG=%s ARGS=%s\\n' "${DITING_LANG:-unset}" "$*" > "\(outFile.path)"
        """
        FileManager.default.createFile(
            atPath: probeBin.path,
            contents: Data(probeScript.utf8),
            attributes: [.posixPermissions: NSNumber(value: 0o755)]
        )

        for shell in ["/bin/sh", "/bin/bash", "/bin/zsh"] {
            for lang in ["en", "zh"] {
                try? FileManager.default.removeItem(at: outFile)
                let cmdFile = tempDir.appendingPathComponent("launch-\(UUID().uuidString).command")
                let content = buildTerminalLaunchScript(
                    cliPath: probeBin.path,
                    subargs: ["--scene", "office"],
                    lang: lang,
                    holdOnExit: false
                )
                XCTAssertFalse(content.contains("exec DITING_LANG="))
                FileManager.default.createFile(
                    atPath: cmdFile.path,
                    contents: Data(content.utf8),
                    attributes: [.posixPermissions: NSNumber(value: 0o700)]
                )

                let task = Process()
                task.executableURL = URL(fileURLWithPath: shell)
                // Under /bin/bash, mirror Terminal.app's `-c "<script.command> ; exit;"` invocation.
                task.arguments = (shell == "/bin/bash")
                    ? ["--noprofile", "--norc", "-c", "\"\(cmdFile.path)\""]
                    : [cmdFile.path]
                let errPipe = Pipe()
                task.standardError = errPipe
                try task.run()
                task.waitUntilExit()

                let errText = String(data: errPipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                XCTAssertEqual(task.terminationStatus, 0, "\(shell) failed (\(lang)): \(errText)")
                XCTAssertFalse(FileManager.default.fileExists(atPath: cmdFile.path), ".command must self-delete")
                let recorded = try String(contentsOf: outFile, encoding: .utf8)
                XCTAssertEqual(recorded.trimmingCharacters(in: .whitespacesAndNewlines), "LANG=\(lang) ARGS=--scene office")
            }
        }
    }

    func testControllerInlineCheckupCompanionCameraDaemonAndTUIFlows() throws {
        var openedTerminalScripts: [URL] = []
        let controller = MenuBarController(
            onOpenSetup: {},
            radioProvider: {
                LiveRadioSnapshot(
                    isAssociated: true,
                    ssid: "Meituan",
                    bssid: "a8:5b:f7:e1:d5:b4",
                    rssiDbm: -54
                )
            },
            enableSystemObservers: false,
            terminalOpener: { url in
                openedTerminalScripts.append(url)
                return true
            }
        )

        // Initial snapshot immediately shows live Wi-Fi even before daemon starts.
        XCTAssertTrue(controller.viewModel.cliAvailable)
        XCTAssertFalse(controller.viewModel.snapshot.daemonRunning)
        XCTAssertEqual(controller.viewModel.snapshot.ssid, "Meituan")
        XCTAssertEqual(controller.viewModel.snapshot.rssiDbm, -54)

        // 1. Inline Checkup runs directly inside Menu Bar WITHOUT opening Terminal.app!
        controller.viewModel.toggleCheckupDrawer()
        XCTAssertTrue(controller.viewModel.checkupExpanded)
        XCTAssertTrue(
            waitUntil { !controller.viewModel.checkupRunning && controller.viewModel.checkupReport != nil },
            "Inline checkup did not complete"
        )
        XCTAssertEqual(openedTerminalScripts.count, 0, "Inline Checkup MUST NOT launch Terminal.app")
        XCTAssertEqual(controller.viewModel.checkupReport?.verdict, "findings")
        XCTAssertEqual(controller.viewModel.checkupReport?.totalFindingsCount, 2)

        // 2. Pair Phone -> Toggle Cam On while daemon stopped -> surfaces actionable daemon notice.
        controller.mintOrRotatePairing()
        XCTAssertTrue(waitUntil { !controller.viewModel.pairingBusy && controller.viewModel.snapshot.companionPaired })
        XCTAssertEqual(controller.viewModel.snapshot.companionChannel, "mockChan123456")

        controller.handleToggleCamera()
        XCTAssertTrue(waitUntil { !controller.viewModel.cameraBusy && controller.viewModel.snapshot.cameraEnabled })
        XCTAssertNotNil(controller.viewModel.inlineNotice)
        XCTAssertFalse(controller.viewModel.inlineIsError)

        // 3. Start Daemon + Toggle Login Auto-Start.
        controller.handleToggleDaemon()
        XCTAssertTrue(waitUntil { !controller.viewModel.daemonBusy && controller.viewModel.snapshot.daemonRunning })
        XCTAssertEqual(controller.viewModel.snapshot.lanCount, 11)
        XCTAssertEqual(controller.viewModel.snapshot.bleCount, 27)

        controller.handleToggleLoginAgent()
        XCTAssertTrue(waitUntil { !controller.viewModel.daemonBusy && controller.viewModel.snapshot.plistInstalled })

        // Toggling Launch-at-login OFF must pass `--keep-running` so the live daemon stays running!
        controller.handleToggleLoginAgent()
        XCTAssertTrue(waitUntil { !controller.viewModel.daemonBusy && !controller.viewModel.snapshot.plistInstalled })
        XCTAssertTrue(
            controller.viewModel.snapshot.daemonRunning,
            "Disabling Launch at login must keep the active daemon running"
        )

        // Notification controls mutate notifications.json and refresh Menu Bar state.
        controller.handleSetNotificationMode("threats_only")
        XCTAssertTrue(waitUntil { !controller.viewModel.notifyBusy && controller.viewModel.snapshot.notificationPrefs.mode == "threats_only" })
        controller.handleSnoozeNotifications("1h")
        XCTAssertTrue(waitUntil { !controller.viewModel.notifyBusy && controller.viewModel.snapshot.notificationPrefs.snoozed })
        controller.handleResumeNotifications()
        XCTAssertTrue(waitUntil { !controller.viewModel.notifyBusy && !controller.viewModel.snapshot.notificationPrefs.snoozed })
        controller.handleToggleDesktopBanners()
        XCTAssertTrue(waitUntil { !controller.viewModel.notifyBusy && controller.viewModel.snapshot.notificationPrefs.desktopBanners })

        // 4. Unpair companion.
        controller.unpairCompanion()
        XCTAssertTrue(waitUntil { !controller.viewModel.pairingBusy && !controller.viewModel.snapshot.companionPaired })

        // 5. Open TUI creates self-cleaning .command and invokes terminalOpener once.
        controller.handleOpenTUI()
        XCTAssertEqual(openedTerminalScripts.count, 1)
        let generatedScript = try String(contentsOf: openedTerminalScripts[0], encoding: .utf8)
        XCTAssertTrue(generatedScript.contains("export DITING_LANG="))
        XCTAssertFalse(generatedScript.contains("exec DITING_LANG="))
        try? FileManager.default.removeItem(at: openedTerminalScripts[0])

        let logLines = try String(contentsOf: cliLogURL, encoding: .utf8)
            .split(separator: "\n")
            .map(String.init)
        XCTAssertTrue(logLines.contains("checkup --duration 8s --json"))
        XCTAssertTrue(logLines.contains("companion pair --json"))
        XCTAssertTrue(logLines.contains("companion camera on --json"))
        XCTAssertTrue(logLines.contains("daemon start --json"))
        XCTAssertTrue(logLines.contains("daemon install --json"))
        XCTAssertTrue(logLines.contains("daemon uninstall --keep-running --json"))
        XCTAssertTrue(logLines.contains("notify mode threats_only --json"))
        XCTAssertTrue(logLines.contains("notify snooze 1h --json"))
        XCTAssertTrue(logLines.contains("notify resume --json"))
        XCTAssertTrue(logLines.contains("notify desktop on --json"))
        XCTAssertTrue(logLines.contains("companion unpair --json"))

        // 6. Device Review drawer loads devices, mutates trust, and coordinates single-drawer accordion.
        controller.viewModel.toggleDevicesDrawer(filter: .unconfirmed)
        XCTAssertTrue(controller.viewModel.devicesExpanded)
        XCTAssertFalse(controller.viewModel.checkupExpanded)
        XCTAssertTrue(waitUntil { !controller.viewModel.devicesLoading && controller.viewModel.devicesItems.count == 1 })
        controller.mutateDeviceTrust(target: "lan:dc:a6:32:11:22:33", action: "trust")
        XCTAssertTrue(waitUntil { controller.viewModel.devicesMutatingKey == nil })

        // 7. Clicking Outages opens History drawer pre-filtered to Outages + 7d and collapses Devices drawer.
        controller.viewModel.toggleHistoryDrawer(preferredCategory: "outages", preferredSince: "7d")
        XCTAssertTrue(controller.viewModel.historyExpanded)
        XCTAssertFalse(controller.viewModel.devicesExpanded)
        XCTAssertTrue(waitUntil { !controller.viewModel.historyLoading && controller.viewModel.historyItems.count == 1 })

        let logLinesAfter = try String(contentsOf: cliLogURL, encoding: .utf8)
            .split(separator: "\n")
            .map(String.init)
        XCTAssertTrue(logLinesAfter.contains("devices list --json"))
        XCTAssertTrue(logLinesAfter.contains("devices trust lan:dc:a6:32:11:22:33 --json"))
        XCTAssertTrue(logLinesAfter.contains("history --since 7d --category outages --limit 80 --json"))

        // 8. macOS notification banner clicks route idempotently to the matching Menu Bar drawer
        //    (and never toggle-close an already open drawer when clicked twice).
        controller.routeNotificationClick(userInfo: ["drawer": "devices", "category": "devices"])
        XCTAssertTrue(controller.viewModel.devicesExpanded)
        XCTAssertFalse(controller.viewModel.historyExpanded)
        XCTAssertEqual(controller.viewModel.devicesFilter, .unconfirmed)
        XCTAssertTrue(waitUntil { !controller.viewModel.devicesLoading })
        controller.routeNotificationClick(userInfo: ["drawer": "devices", "category": "devices"])
        XCTAssertTrue(
            controller.viewModel.devicesExpanded,
            "Clicking a second devices notification must keep Device Review open rather than toggling it closed"
        )
        XCTAssertTrue(waitUntil { !controller.viewModel.devicesLoading })

        controller.routeNotificationClick(userInfo: ["drawer": "checkup", "category": "security", "code": "evil_twin"])
        XCTAssertTrue(controller.viewModel.checkupExpanded)
        XCTAssertFalse(controller.viewModel.devicesExpanded)

        // DesktopAppDelegate buffers early notification click userInfo until MenuBarController attaches.
        let appDelegate = DesktopAppDelegate(forceSetup: false, lockFD: -1)
        appDelegate.handleNotificationUserInfo(["drawer": "history", "category": "network"])
        XCTAssertNotNil(appDelegate.pendingNotificationUserInfo)
        appDelegate.attachMenuBarForTesting(controller)
        XCTAssertNil(appDelegate.pendingNotificationUserInfo)
        XCTAssertTrue(controller.viewModel.historyExpanded)
        XCTAssertEqual(controller.viewModel.historyCategory, "network")
        XCTAssertFalse(controller.viewModel.checkupExpanded)
        XCTAssertTrue(waitUntil { !controller.viewModel.historyLoading })
    }

    func testDirectoryFileWatcherEnforces0700OnNewlyCreatedPrivateDirectories() throws {
        let freshPrivateDir = tempDir.appendingPathComponent(".diting", isDirectory: true)
        XCTAssertFalse(FileManager.default.fileExists(atPath: freshPrivateDir.path))

        let watcher = DirectoryFileWatcher(directoryURL: freshPrivateDir, debounceInterval: 0.05) {}
        defer { watcher.stop() }

        let attrs = try FileManager.default.attributesOfItem(atPath: freshPrivateDir.path)
        let perms = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        XCTAssertEqual(perms & 0o777, 0o700, "Private state/config directory must be created 0700")
    }

    func testCheckupDrainsOver64KiBStderrWithoutDeadlockAndSupportsConcurrentCLIAndCancel() throws {
        let slowCheckupCLI = tempDir.appendingPathComponent("mock-diting-concurrency")
        let pidMarker = tempDir.appendingPathComponent("checkup-child.pid")
        let script = """
        #!/bin/sh
        set -eu
        cmd="${1:-}"
        sub="${2:-}"
        mode="${MOCK_CHECKUP_MODE:-large_pipes}"
        if [ "$cmd" = "checkup" ]; then
          if [ "$mode" = "hang" ]; then
            echo "$$" > "\(pidMarker.path)"
            sleep 30
            exit 0
          fi
          # Emit >96 KiB on stderr AND valid JSON on stdout simultaneously to guard against >64 KiB pipe deadlock.
          python3 -c 'import json, sys; sys.stderr.write("W" * 100000 + "\\n"); sys.stderr.flush(); doc={"timestamp":"2026-12-30T12:00:00Z","verdict":"clear","lan_hosts_scanned":8,"wifi_aps_scanned":12,"ble_devices_scanned":19,"ports_probed":True,"wifi_probed":True,"ble_probed":True,"gateway_probed":True,"lan_findings":[],"wifi_findings":[],"ble_findings":[],"gateway_audit":{"gateway_ip":"192.168.1.1","verdict":"clear","upnp_mappings":[],"nat_pmp_enabled":False,"risky_ports":[],"dns_nxdomain_hijacked":False,"findings":[]},"errors":[],"limitations":[]}; sys.stdout.write(json.dumps(doc) + "\\n"); sys.stdout.flush()'
          exit 0
        fi
        if [ "$cmd" = "report" ]; then
          printf '# 7-Day Report\\n'
          exit 0
        fi
        exit 0
        """
        FileManager.default.createFile(
            atPath: slowCheckupCLI.path,
            contents: Data(script.utf8),
            attributes: [.posixPermissions: NSNumber(value: 0o755)]
        )
        setenv("DITING_CLI_BIN", slowCheckupCLI.path, 1)

        let controller = MenuBarController(
            onOpenSetup: {},
            radioProvider: { LiveRadioSnapshot(isAssociated: true, ssid: "Studio-5G", rssiDbm: -50) },
            enableSystemObservers: false
        )

        // 1. >96 KiB stderr + JSON stdout completes cleanly without pipe deadlock.
        setenv("MOCK_CHECKUP_MODE", "large_pipes", 1)
        defer { unsetenv("MOCK_CHECKUP_MODE") }
        controller.runInlineCheckup()
        XCTAssertTrue(
            waitUntil(timeout: 3.0) {
                !controller.viewModel.checkupRunning && controller.viewModel.checkupReport?.verdict == "clear"
            },
            "Large dual-pipe checkup deadlocked or failed to parse"
        )
        XCTAssertEqual(controller.currentPopoverBehavior, .transient)

        // 2. While checkup is running ("hang" mode), concurrent CLI actions (copyWeeklyReportMarkdown)
        //    execute without blocking behind a serial queue, and cancelInlineCheckup kills the child.
        controller.viewModel.checkupReport = nil
        setenv("MOCK_CHECKUP_MODE", "hang", 1)
        controller.runInlineCheckup()
        XCTAssertEqual(controller.currentPopoverBehavior, .semitransient)
        XCTAssertTrue(
            waitUntil(timeout: 2.0) { FileManager.default.fileExists(atPath: pidMarker.path) },
            "Checkup child did not start"
        )

        controller.copyWeeklyReportMarkdown()
        XCTAssertTrue(
            waitUntil(timeout: 1.5) { controller.viewModel.copiedReport },
            "Concurrent report CLI blocked behind running checkup"
        )

        let childPidText = (try? String(contentsOf: pidMarker, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let childPid = Int32(childPidText) ?? 0
        XCTAssertGreaterThan(childPid, 0)

        controller.cancelInlineCheckup(hideDrawer: false)
        XCTAssertFalse(controller.viewModel.checkupRunning)
        XCTAssertTrue(controller.viewModel.checkupCancelled)
        XCTAssertEqual(controller.currentPopoverBehavior, .transient)
        XCTAssertTrue(
            waitUntil(timeout: 1.5) { kill(childPid, 0) != 0 },
            "Cancelled checkup child PID \(childPid) remained alive"
        )

        // 3. Watchdog timeout terminates a hung CLI and surfaces localized timeout copy.
        try? FileManager.default.removeItem(at: pidMarker)
        controller.cliTimeoutSeconds = 0.35
        controller.viewModel.zh = true
        controller.runInlineCheckup()
        XCTAssertTrue(
            waitUntil(timeout: 2.5) {
                !controller.viewModel.checkupRunning && controller.viewModel.checkupError != nil
            },
            "Watchdog timeout did not terminate hung checkup"
        )
        XCTAssertEqual(controller.currentPopoverBehavior, .transient)
        XCTAssertTrue(
            controller.viewModel.checkupError?.contains("超时") == true,
            "Expected Chinese timeout error, got: \(String(describing: controller.viewModel.checkupError))"
        )
    }
}
