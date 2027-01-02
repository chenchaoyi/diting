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

    func testPrivateRouterIPv4ValidationCompanionPeersUpnpRulesDevicesAndHistoryParsing() throws {
        // 1. Strict RFC 1918 router IPv4 validation (`Open Router Admin` guard).
        XCTAssertTrue(isPrivateRouterIPv4("192.168.3.1"))
        XCTAssertTrue(isPrivateRouterIPv4("10.0.0.1"))
        XCTAssertTrue(isPrivateRouterIPv4("172.16.0.1"))
        XCTAssertTrue(isPrivateRouterIPv4("172.31.255.254"))
        XCTAssertFalse(isPrivateRouterIPv4("8.8.8.8"))
        XCTAssertFalse(isPrivateRouterIPv4("172.32.0.1"))
        XCTAssertFalse(isPrivateRouterIPv4("127.0.0.1"))
        XCTAssertFalse(isPrivateRouterIPv4("192.168.3.0"))
        XCTAssertFalse(isPrivateRouterIPv4("192.168.3.255"))
        XCTAssertFalse(isPrivateRouterIPv4("javascript:alert(1)"))
        XCTAssertFalse(isPrivateRouterIPv4(nil))

        // 2. Companion peer identity snapshot (`awaiting_scan` -> active peer).
        let cfgDir = URL(fileURLWithPath: ProcessInfo.processInfo.environment["DITING_CONFIG_DIR"]!)
        let compURL = cfgDir.appendingPathComponent("diting-companion.json")
        let compDoc: [String: Any] = [
            "version": 4,
            "relay_url": "https://diting-relay.ccy.dev",
            "channel": "ebYmPeerChan01",
            "key_b64": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "camera_enabled": false,
        ]
        try JSONSerialization.data(withJSONObject: compDoc).write(to: compURL)

        let snapAwaiting = readLiveMenuSnapshot(radioProvider: { LiveRadioSnapshot(isAssociated: false) })
        XCTAssertTrue(snapAwaiting.companionPaired)
        XCTAssertTrue(snapAwaiting.companionAwaitingScan)
        XCTAssertTrue(snapAwaiting.companionPeers.isEmpty)

        let peersURL = cfgDir.appendingPathComponent("diting-companion.peers.json")
        let peersDoc: [String: Any] = [
            "channel": "ebYmPeerChan01",
            "peers": [
                [
                    "peer_id": "a1b2c3d4e5f60718",
                    "device_name": "ccy's iPhone",
                    "device_model": "iPhone 16 Pro",
                    "platform": "iOS",
                    "os_version": "26.2",
                    "app_version": "0.9.3+35",
                    "last_seen": "2027-01-01T14:00:00+08:00",
                ]
            ],
        ]
        try JSONSerialization.data(withJSONObject: peersDoc).write(to: peersURL)

        let snapWithPeer = readLiveMenuSnapshot(radioProvider: { LiveRadioSnapshot(isAssociated: false) })
        XCTAssertTrue(snapWithPeer.companionPaired)
        XCTAssertFalse(snapWithPeer.companionAwaitingScan)
        XCTAssertEqual(snapWithPeer.companionPeers.count, 1)
        XCTAssertEqual(snapWithPeer.companionPeers[0].primaryDisplayName(zh: false), "ccy's iPhone")
        XCTAssertEqual(snapWithPeer.companionPeers[0].compactVersionBadge(), "v0.9.3")

        // 3. Checkup UPnP port-forwarding rule parsing + host label enrichment + Markdown.
        let checkupRaw: [String: Any] = [
            "verdict": "findings",
            "timestamp": "2027-01-01T14:00:00+08:00",
            "lan_hosts_scanned": 8,
            "wifi_aps_scanned": 12,
            "ble_devices_scanned": 32,
            "ports_probed": true,
            "wifi_probed": true,
            "ble_probed": true,
            "gateway_probed": true,
            "lan_findings": [],
            "wifi_findings": [],
            "ble_findings": [],
            "gateway_audit": [
                "gateway_ip": "192.168.3.1",
                "verdict": "findings",
                "upnp_mappings": [
                    [
                        "protocol": "TCP",
                        "external_port": 51413,
                        "internal_client": "192.168.3.28",
                        "internal_port": 51413,
                        "description": "Transmission",
                    ]
                ],
                "nat_pmp_enabled": false,
                "risky_ports": [],
                "dns_nxdomain_hijacked": false,
                "findings": ["UPnP IGD has 1 active port-forwarding rule(s)"],
            ],
        ]
        let rep = CheckupReportSnapshot.parse(
            try JSONSerialization.data(withJSONObject: checkupRaw),
            hostLabelsByIP: ["192.168.3.28": "Home-NAS"]
        )
        XCTAssertEqual(rep?.gateway?.upnpRules.count, 1)
        XCTAssertEqual(
            rep?.gateway?.upnpRules.first?.formattedLine(),
            "TCP :51413 -> 192.168.3.28:51413 · Home-NAS (Transmission)"
        )
        XCTAssertTrue(rep?.formattedMarkdown(zh: false).contains("## UPnP Port-Forwarding Rules") == true)
        XCTAssertTrue(rep?.formattedMarkdown(zh: true).contains("## UPnP 端口映射规则") == true)

        // 4. DeviceReviewItem & HistoryTimelineItem JSON response parsers.
        let devJSON = """
        {"counts":{"online_lan":2,"unconfirmed_lan":1,"active_unconfirmed_lan":1,"suspicious":0},"devices":[{"key":"lan:dc:a6:32:11:22:33","kind":"lan","raw_id":"dc:a6:32:11:22:33","display_name":"Home-NAS","vendor":"Synology","ip":"192.168.3.28","active_now":true,"trust_state":"unconfirmed","days_seen":3,"dwell_ewma_s":3600,"todo_hint":"Confirm if yours."}]}
        """
        let parsedDevs = DeviceReviewItem.parseResponse(Data(devJSON.utf8))
        XCTAssertEqual(parsedDevs?.items.count, 1)
        XCTAssertEqual(parsedDevs?.unconfirmedLan, 1)

        let histJSON = """
        {"counts":{"all":1,"outages":1},"entries":[{"id":"out:1","ts":"2027-01-01T12:00:00+08:00","category":"outages","event_type":"outage","severity":"critical","target":"wan","duration_s":24.0,"ssid":"Home-5G","gateway_ip":"192.168.3.1","title":"ISP / WAN outage (24.0s)","summary":"Upstream timed out","todo":"Check optical modem"}]}
        """
        let parsedHist = HistoryTimelineItem.parseResponse(Data(histJSON.utf8))
        XCTAssertEqual(parsedHist?.items.count, 1)
        XCTAssertEqual(parsedHist?.counts["outages"], 1)

        // 5. NotificationPrefsSnapshot parsing + notification collapse ID + known_device checkup filtering.
        let npRaw: [String: Any] = [
            "mode": "threats_only",
            "desktop_banners": true,
            "mobile_push": false,
            "cooldown_s": 1800,
            "snooze_until": "2027-01-02T14:00:00Z",
        ]
        let nowBefore = parseISO8601EpochSeconds("2027-01-02T13:30:00Z")!
        let npActive = NotificationPrefsSnapshot.parse(npRaw, nowEpoch: nowBefore)
        XCTAssertEqual(npActive.mode, "threats_only")
        XCTAssertTrue(npActive.desktopBanners)
        XCTAssertFalse(npActive.mobilePush)
        XCTAssertEqual(npActive.cooldownS, 1800)
        XCTAssertTrue(npActive.snoozed)

        let nowAfter = parseISO8601EpochSeconds("2027-01-02T14:30:00Z")!
        XCTAssertFalse(NotificationPrefsSnapshot.parse(npRaw, nowEpoch: nowAfter).snoozed)

        let parsedNotify = parseNotifyArgs(["--title", "diting", "--body", "ARP spoofing detected", "--id", "custom.id"])
        XCTAssertEqual(parsedNotify.title, "diting")
        XCTAssertEqual(parsedNotify.identifier, "custom.id")
        XCTAssertEqual(
            collapseIdentifierForNotification(title: "diting", body: "ARP spoofing detected"),
            "diting.alert.security"
        )
        XCTAssertEqual(
            collapseIdentifierForNotification(title: "diting", body: "ISP outage recovered"),
            "diting.alert.connectivity"
        )

        let knownCamCheckup: [String: Any] = [
            "verdict": "clear",
            "lan_hosts_scanned": 31,
            "ports_probed": true,
            "lan_findings": [
                [
                    "ip": "192.168.124.9",
                    "vendor": "Hikvision",
                    "known_device": true,
                    "confidence": "high",
                    "reasons": ["Open RTSP port 554"],
                ],
                [
                    "ip": "192.168.124.10",
                    "vendor": "Hikvision",
                    "known_device": true,
                    "confidence": "high",
                    "reasons": ["Open RTSP port 554"],
                ],
            ],
            "gateway_audit": [
                "gateway_ip": "192.168.124.1",
                "verdict": "findings",
                "risky_ports": [23],
                "findings": ["Telnet 23 open"],
                "findings_detail": [
                    [
                        "code": "telnet_exposed",
                        "severity": "high",
                        "title": "Router Telnet port 23 is open",
                        "why": "Telnet exposes unencrypted login on your LAN.",
                        "remediation": "Disable Telnet in router admin.",
                    ]
                ],
            ],
        ]
        let knownParsed = CheckupReportSnapshot.parse(try JSONSerialization.data(withJSONObject: knownCamCheckup))
        XCTAssertEqual(knownParsed?.lanFindings.count, 0, "Confirmed household cameras must not appear as unknown alarm findings")
        XCTAssertEqual(knownParsed?.knownCamerasCount, 2)
        XCTAssertEqual(knownParsed?.gateway?.findingsDetail.count, 1)
        XCTAssertEqual(knownParsed?.gateway?.findingsDetail.first?.code, "telnet_exposed")
    }
}
