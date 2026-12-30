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
}
