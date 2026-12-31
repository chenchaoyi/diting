import AppKit
import Foundation
import XCTest
@testable import DitingAppCore

final class MenuBarModelAndSnapshotTests: XCTestCase {
    private var tempDir: URL!

    override func setUpWithError() throws {
        try super.setUpWithError()
        tempDir = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            .appendingPathComponent("diting-menubar-l1-\(UUID().uuidString)", isDirectory: true)
        let stateDir = tempDir.appendingPathComponent("state", isDirectory: true)
        let cfgDir = tempDir.appendingPathComponent("cfg", isDirectory: true)
        let agentsDir = tempDir.appendingPathComponent("agents", isDirectory: true)
        try FileManager.default.createDirectory(at: stateDir, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: cfgDir, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: agentsDir, withIntermediateDirectories: true)

        setenv("DITING_STATE_DIR", stateDir.path, 1)
        setenv("DITING_CONFIG_DIR", cfgDir.path, 1)
        setenv("DITING_LAUNCH_AGENTS_DIR", agentsDir.path, 1)
        unsetenv("DITING_COMPANION_STATE")
    }

    override func tearDownWithError() throws {
        unsetenv("DITING_STATE_DIR")
        unsetenv("DITING_CONFIG_DIR")
        unsetenv("DITING_LAUNCH_AGENTS_DIR")
        unsetenv("DITING_COMPANION_STATE")
        if let tempDir {
            try? FileManager.default.removeItem(at: tempDir)
        }
        try super.tearDownWithError()
    }

    func testLiveSnapshotSurfacesInProcessWiFiWhenDaemonStopped() throws {
        // Write historical daemon-status.json from a stopped daemon; live radio is associated.
        let statusURL = ditingStateDirURL().appendingPathComponent("daemon-status.json")
        let staleDoc: [String: Any] = [
            "running": false,
            "version": "3.1.0",
            "link_state": "associated",
            "ssid": "OldFrozenSSID",
            "gateway_rtt_ms": 9.4,
            "wan_rtt_ms": 33.1,
            "lan_count": 19,
            "ble_count": 42,
            "recent_outages": 1,
        ]
        try JSONSerialization.data(withJSONObject: staleDoc).write(to: statusURL)

        let snap = readLiveMenuSnapshot(
            radioProvider: {
                LiveRadioSnapshot(
                    isAssociated: true,
                    ssid: "Meituan",
                    bssid: "a8:5b:f7:e1:d5:b4",
                    rssiDbm: -54
                )
            },
            nowEpoch: 1_800_000_000
        )

        XCTAssertFalse(snap.daemonRunning)
        XCTAssertTrue(snap.isAssociated)
        XCTAssertEqual(snap.ssid, "Meituan")
        XCTAssertEqual(snap.rssiDbm, -54)
        // Stopped daemon must never display frozen RTT/LAN/BLE telemetry.
        XCTAssertNil(snap.gatewayRttMs)
        XCTAssertNil(snap.wanRttMs)
        XCTAssertEqual(snap.lanCount, 0)
        XCTAssertEqual(snap.bleCount, 0)
        XCTAssertEqual(snap.recentOutages, 1)
    }

    func testLiveSnapshotRecoversFromStaleOrWarmingUpDaemonStatus() throws {
        // Simulate a live daemon PID whose daemon-status.json is frozen at boot
        // with link_state="disassociated" and an outdated updated_at timestamp.
        let lockURL = ditingStateDirURL().appendingPathComponent("daemon.lock")
        let lockDoc: [String: Any] = ["pid": Int(getpid())]
        try JSONSerialization.data(withJSONObject: lockDoc).write(to: lockURL)

        let statusURL = ditingStateDirURL().appendingPathComponent("daemon-status.json")
        let frozenDoc: [String: Any] = [
            "running": true,
            "pid": Int(getpid()),
            "updated_at": "2026-12-30T10:00:00Z",
            "link_state": "disassociated",
            "gateway_rtt_ms": 88.0,
            "lan_count": 7,
            "ble_count": 15,
            "scene": "office",
        ]
        try JSONSerialization.data(withJSONObject: frozenDoc).write(to: statusURL)

        // Advance clock 10 minutes past updated_at.
        let frozenEpoch = parseISO8601EpochSeconds("2026-12-30T10:00:00Z")!
        let snap = readLiveMenuSnapshot(
            radioProvider: {
                LiveRadioSnapshot(
                    isAssociated: true,
                    ssid: "Meituan",
                    bssid: "a8:5b:f7:e1:d5:b4",
                    rssiDbm: -53
                )
            },
            nowEpoch: frozenEpoch + 600.0
        )

        XCTAssertTrue(snap.daemonRunning)
        XCTAssertTrue(snap.isAssociated)
        XCTAssertEqual(snap.linkState, "associated")
        XCTAssertEqual(snap.ssid, "Meituan")
        XCTAssertEqual(snap.rssiDbm, -53)
        // Stale RTT must not linger when status is >15s old.
        XCTAssertNil(snap.gatewayRttMs)
        XCTAssertEqual(snap.scene, "office")
    }

    func testLiveSnapshotIgnoresDeadDaemonLockPIDAndReadsCompanionConfig() throws {
        let lockURL = ditingStateDirURL().appendingPathComponent("daemon.lock")
        try JSONSerialization.data(withJSONObject: ["pid": 999_998]).write(to: lockURL)

        let cfgURL = URL(fileURLWithPath: ProcessInfo.processInfo.environment["DITING_CONFIG_DIR"]!)
            .appendingPathComponent("diting-companion.json")
        let compDoc: [String: Any] = [
            "version": 4,
            "relay_url": "https://diting-relay.ccy.dev",
            "channel": "ebYmTestChannel123456",
            "key_b64": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "camera_enabled": true,
        ]
        try JSONSerialization.data(withJSONObject: compDoc).write(to: cfgURL)

        let plistURL = launchAgentPlistURL()
        try Data("plist".utf8).write(to: plistURL)

        let snap = readLiveMenuSnapshot(
            radioProvider: { LiveRadioSnapshot(isAssociated: false) }
        )

        XCTAssertFalse(snap.daemonRunning)
        XCTAssertTrue(snap.plistInstalled)
        XCTAssertTrue(snap.companionPaired)
        XCTAssertTrue(snap.cameraEnabled)
        XCTAssertEqual(snap.companionChannel, "ebYmTestChannel123456")
        XCTAssertNotNil(snap.companionQRURI)
        XCTAssertTrue(snap.companionQRURI!.hasPrefix("diting-pair://v4/ebYmTestChannel123456?"))
    }

    func testDecodeCachedScanRecordValidatesAgeAndRedactedPlaceholder() throws {
        let freshDict: NSDictionary = [
            "SSID_STR": "Studio-5G",
            "BSSID": "AA:BB:CC:11:22:33",
            "AGE": NSNumber(value: 1_200),
        ]
        let freshData = try NSKeyedArchiver.archivedData(
            withRootObject: freshDict,
            requiringSecureCoding: false
        )
        let fresh = decodeCachedScanRecord(freshData)
        XCTAssertEqual(fresh.ssid, "Studio-5G")
        XCTAssertEqual(fresh.bssid, "aa:bb:cc:11:22:33")

        let redactedDict: NSDictionary = [
            "SSID_STR": "",
            "BSSID": "02:00:00:00:00:00",
            "AGE": NSNumber(value: 500),
        ]
        let redactedData = try NSKeyedArchiver.archivedData(
            withRootObject: redactedDict,
            requiringSecureCoding: false
        )
        let redacted = decodeCachedScanRecord(redactedData)
        XCTAssertNil(redacted.ssid)
        XCTAssertNil(redacted.bssid)

        let staleDict: NSDictionary = [
            "SSID_STR": "Old-AP",
            "BSSID": "aa:bb:cc:dd:ee:ff",
            "AGE": NSNumber(value: 45_000),
        ]
        let staleData = try NSKeyedArchiver.archivedData(
            withRootObject: staleDict,
            requiringSecureCoding: false
        )
        let stale = decodeCachedScanRecord(staleData)
        XCTAssertNil(stale.ssid)
        XCTAssertNil(stale.bssid)
    }

    func testCheckupReportSnapshotParsesAllFourPlanesAndFormatsBilingualMarkdown() throws {
        let raw: [String: Any] = [
            "timestamp": "2026-12-30T11:20:00Z",
            "verdict": "findings",
            "lan_hosts_scanned": 14,
            "wifi_aps_scanned": 22,
            "ble_devices_scanned": 31,
            "ports_probed": true,
            "wifi_probed": true,
            "ble_probed": true,
            "gateway_probed": true,
            "lan_findings": [
                [
                    "ip": "192.168.1.88",
                    "vendor": "Hikvision",
                    "label": "IPCam-Bedroom",
                    "confidence": "high",
                    "open_ports": [554, 8000],
                    "reasons": ["Open RTSP port 554", "Hikvision OUI"],
                ],
            ],
            "wifi_findings": [
                [
                    "ssid": "V380-99281",
                    "bssid": "10:20:30:40:50:60",
                    "rssi_dbm": -46,
                    "confidence": "high",
                    "reasons": ["Direct spy-camera SSID prefix V380"],
                ],
            ],
            "ble_findings": [
                [
                    "identifier": "tracker-1",
                    "label": "Separated AirTag",
                    "rssi_dbm": -58,
                    "confidence": "medium",
                    "reasons": ["Separated Apple Find My 0x12 beacon"],
                ],
            ],
            "gateway_audit": [
                "gateway_ip": "192.168.1.1",
                "verdict": "findings",
                "upnp_mappings": [["external_port": 554]],
                "nat_pmp_enabled": true,
                "risky_ports": [23, 7547],
                "dns_nxdomain_hijacked": true,
                "findings": ["Telnet 23 open", "UPnP port 554 forwarded"],
            ],
            "errors": [],
        ]
        let data = try JSONSerialization.data(withJSONObject: raw)
        guard let rep = CheckupReportSnapshot.parse(data) else {
            return XCTFail("Expected CheckupReportSnapshot.parse to succeed")
        }

        XCTAssertEqual(rep.verdict, "findings")
        XCTAssertEqual(rep.lanHostsScanned, 14)
        XCTAssertEqual(rep.wifiApsScanned, 22)
        XCTAssertEqual(rep.bleDevicesScanned, 31)
        XCTAssertEqual(rep.lanFindings.count, 1)
        XCTAssertEqual(rep.wifiFindings.count, 1)
        XCTAssertEqual(rep.bleFindings.count, 1)
        XCTAssertEqual(rep.gatewayFindingCount, 2)
        XCTAssertEqual(rep.totalFindingsCount, 5)
        XCTAssertEqual(rep.allFindings.count, 4)

        let mdEN = rep.formattedMarkdown(zh: false)
        XCTAssertTrue(mdEN.contains("# diting Room Privacy & Router Checkup"))
        XCTAssertTrue(mdEN.contains("IPCam-Bedroom (192.168.1.88)"))
        XCTAssertTrue(mdEN.contains("V380-99281"))
        XCTAssertTrue(mdEN.contains("Physical boundary"))

        let mdZH = rep.formattedMarkdown(zh: true)
        XCTAssertTrue(mdZH.contains("# diting 房间隐私与路由器安全体检"))
        XCTAssertTrue(mdZH.contains("发现 5 项风险提示"))
        XCTAssertTrue(mdZH.contains("物理边界说明"))
    }

    func testPairingURIStatusBarIconAndCLIArgValidation() {
        XCTAssertNil(buildDitingPairingURI(version: 4, channel: "bad/chan", keyB64: "k", relayURL: "https://r"))
        let uri = buildDitingPairingURI(
            version: 4,
            channel: "chan_01",
            keyB64: "key+slash/=",
            relayURL: "https://diting-relay.ccy.dev",
            fingerprint: "fp12"
        )
        XCTAssertEqual(
            uri,
            "diting-pair://v4/chan_01?k=key%2Bslash%2F%3D&relay=https%3A%2F%2Fditing-relay.ccy.dev&fp=fp12"
        )

        var snap = MenuSnapshot()
        XCTAssertEqual(dotStateForSnapshot(snap), .off)
        snap.daemonRunning = true
        XCTAssertEqual(dotStateForSnapshot(snap), .alert)
        snap.linkState = "associated"
        XCTAssertEqual(dotStateForSnapshot(snap), .warning) // SSID nil while associated -> redacted warning
        snap.ssid = "Meituan"
        XCTAssertEqual(dotStateForSnapshot(snap), .healthy)
        snap.wanLossPct = 25.0
        XCTAssertEqual(dotStateForSnapshot(snap), .alert)

        let icon = makeDitingStatusBarIcon(darkMenuBar: true, daemonRunning: true, dotState: .healthy)
        XCTAssertEqual(icon.size, NSSize(width: 25.0, height: 18.0))
        XCTAssertNotNil(icon.tiffRepresentation)

        let stripped = stripLaunchServicesProcessSerialArgs(["/Applications/diting.app/Contents/MacOS/diting-app", "-psn_0_12345", "--setup"])
        XCTAssertEqual(stripped, ["--setup"])
        XCTAssertNil(firstUnknownGUIArg(["--menubar", "-AppleLanguages", "(zh-Hans)", "-NSQuitAlwaysKeepsWindows", "NO"]))
        XCTAssertEqual(firstUnknownGUIArg(["--menubar", "bogus-cmd"]), "bogus-cmd")
    }

    func testDaemonFlockLivenessRejectsRecycledPIDWhenFlockUnlockedAndAcceptsLockedFlock() throws {
        let stateDir = ditingStateDirURL()
        let lockURL = stateDir.appendingPathComponent("daemon.lock")
        let flockURL = stateDir.appendingPathComponent("daemon.flock")

        // Write our own live PID into daemon.lock to simulate PID recycling after a crash,
        // and create an UNLOCKED daemon.flock file on disk.
        try JSONSerialization.data(withJSONObject: ["pid": Int(getpid())]).write(to: lockURL)
        try Data().write(to: flockURL)

        XCTAssertFalse(
            isDaemonAliveInStateDir(stateDir, pid: Int(getpid())),
            "Unlocked daemon.flock must reject a recycled live PID"
        )
        let snapUnlocked = readLiveMenuSnapshot(
            radioProvider: { LiveRadioSnapshot(isAssociated: true, ssid: "Studio-5G", rssiDbm: -50) }
        )
        XCTAssertFalse(snapUnlocked.daemonRunning)

        // Now hold an active kernel LOCK_EX on daemon.flock from this test descriptor.
        let fd = open(flockURL.path, O_RDWR)
        XCTAssertGreaterThanOrEqual(fd, 0)
        defer {
            _ = flock(fd, LOCK_UN)
            close(fd)
        }
        XCTAssertEqual(flock(fd, LOCK_EX | LOCK_NB), 0)

        XCTAssertTrue(
            isDaemonAliveInStateDir(stateDir, pid: Int(getpid())),
            "Held LOCK_EX on daemon.flock must report daemon alive"
        )
        let snapLocked = readLiveMenuSnapshot(
            radioProvider: { LiveRadioSnapshot(isAssociated: true, ssid: "Studio-5G", rssiDbm: -50) }
        )
        XCTAssertTrue(snapLocked.daemonRunning)
        XCTAssertEqual(snapLocked.daemonPid, Int(getpid()))
    }

    func testWarmingUpDaemonStatusFallsBackToLiveRadioWithoutStaleRTT() throws {
        let stateDir = ditingStateDirURL()
        try JSONSerialization.data(withJSONObject: ["pid": Int(getpid())])
            .write(to: stateDir.appendingPathComponent("daemon.lock"))
        let nowISO = ISO8601DateFormatter().string(from: Date())
        let warmingDoc: [String: Any] = [
            "running": true,
            "warming_up": true,
            "pid": Int(getpid()),
            "updated_at": nowISO,
            "scene": "home",
        ]
        try JSONSerialization.data(withJSONObject: warmingDoc)
            .write(to: stateDir.appendingPathComponent("daemon-status.json"))

        let snap = readLiveMenuSnapshot(
            radioProvider: {
                LiveRadioSnapshot(
                    isAssociated: true,
                    ssid: "Warmup-WiFi",
                    bssid: "aa:bb:cc:11:22:33",
                    rssiDbm: -49
                )
            }
        )
        XCTAssertTrue(snap.daemonRunning)
        XCTAssertTrue(snap.isAssociated)
        XCTAssertEqual(snap.ssid, "Warmup-WiFi")
        XCTAssertEqual(snap.rssiDbm, -49)
        XCTAssertNil(snap.gatewayRttMs)
        XCTAssertEqual(snap.scene, "home")
    }

    func testLocalizeCheckupReasonTranslatesStructuredReasonsInChineseMode() {
        XCTAssertEqual(
            localizeCheckupReason("ONVIF WS-Discovery (Hikvision DS-2CD)", zh: true),
            "ONVIF 设备发现（Hikvision DS-2CD）"
        )
        XCTAssertEqual(
            localizeCheckupReason("camera ports open: 554 (RTSP), 8000 (Camera-SDK/HTTP)", zh: true),
            "开放摄像头端口：554 (RTSP), 8000 (Camera-SDK/HTTP)"
        )
        XCTAssertEqual(
            localizeCheckupReason("risky gateway ports open: 23, 7547", zh: true),
            "网关开放高危端口：23, 7547"
        )
        XCTAssertEqual(
            localizeCheckupReason("UPnP IGD has 2 active port-forwarding rule(s)", zh: true),
            "UPnP IGD 存在 2 条生效的端口映射规则"
        )
        // English mode leaves wire strings untouched.
        let raw = "camera ports open: 554 (RTSP)"
        XCTAssertEqual(localizeCheckupReason(raw, zh: false), raw)
        XCTAssertEqual(localizeCheckupTitle("(hidden SSID)", zh: true), "<隐藏 SSID>")
        XCTAssertEqual(localizeCheckupTitle("Router / Gateway", zh: true), "路由器 / 网关")
        XCTAssertEqual(localizeCheckupTitle("Unknown tracker", zh: true), "未知追踪器")
        XCTAssertEqual(localizeCheckupTitle("Apple AirTag / Find My", zh: true), "Apple AirTag / 查找配件")
        XCTAssertEqual(localizeCheckupTitle("Apple Find My tracker", zh: true), "Apple 查找追踪器")
        XCTAssertEqual(localizeCheckupTitle("Google Find My tracker", zh: true), "Google 查找设备追踪器")
        XCTAssertEqual(localizeCheckupTitle("Tile Tracker", zh: true), "Tile 防丢器")
        XCTAssertEqual(localizeCheckupTitle("Chipolo Tracker", zh: true), "Chipolo 防丢器")
        XCTAssertEqual(localizeCheckupTitle("(hidden SSID)", zh: false), "(hidden SSID)")
    }

    func testDotStateScopesUnconfirmedLanWarningToHomeSceneAndFormatsLowCheckupSeverity() throws {
        var officeSnap = MenuSnapshot()
        officeSnap.daemonRunning = true
        officeSnap.linkState = "associated"
        officeSnap.ssid = "OfficeCorp"
        officeSnap.scene = "office"
        officeSnap.weekly = WeeklySummarySnapshot.parse([
            "score": 94,
            "grade": "A",
            "uptime_pct": 99.98,
            "outage_count": 0,
            "total_downtime_s": 0.0,
            "unconfirmed_lan_count": 34,
        ])
        XCTAssertEqual(
            dotStateForSnapshot(officeSnap),
            .healthy,
            "Office scene must not lock status bar dot to orange warning for colleague LAN hosts"
        )

        var homeSnap = officeSnap
        homeSnap.scene = "home"
        homeSnap.ssid = "Home5G"
        XCTAssertEqual(
            dotStateForSnapshot(homeSnap),
            .warning,
            "Home scene must still warn when unconfirmed LAN hosts exist"
        )

        let checkupDoc: [String: Any] = [
            "verdict": "findings",
            "timestamp": "2026-12-31T22:00:00+08:00",
            "lan_hosts_scanned": 5,
            "lan_findings": [
                [
                    "ip": "192.168.124.20",
                    "confidence": "low",
                    "vendor": "Espressif",
                    "reasons": ["generic web port open: 8080", "camera vendor OUI"],
                ]
            ],
        ]
        let checkupData = try JSONSerialization.data(withJSONObject: checkupDoc)
        let parsed = CheckupReportSnapshot.parse(checkupData)
        XCTAssertNotNil(parsed)
        let mdZh = parsed?.formattedMarkdown(zh: true) ?? ""
        let mdEn = parsed?.formattedMarkdown(zh: false) ?? ""
        XCTAssertTrue(mdZh.contains("[提示]"), "Low confidence must render as [提示] in ZH Markdown: \(mdZh)")
        XCTAssertTrue(mdEn.contains("[LOW]"), "Low confidence must render as [LOW] in EN Markdown: \(mdEn)")
    }
}
