import CoreGraphics
import Foundation
import XCTest
@testable import DitingAppCore

final class HelperCoreTests: XCTestCase {
    private var tempDir: URL!

    override func setUpWithError() throws {
        try super.setUpWithError()
        tempDir = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            .appendingPathComponent("diting-helper-core-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        setenv("DITING_STATE_DIR", tempDir.path, 1)
    }

    override func tearDownWithError() throws {
        unsetenv("DITING_STATE_DIR")
        unsetenv("DITING_LANG")
        if let tempDir {
            try? FileManager.default.removeItem(at: tempDir)
        }
        try super.tearDownWithError()
    }

    func testDecodeBeaconIEsExtractsBssLoad80211kvrAndStopsCleanlyOnTruncatedTail() {
        // IE 11 (BSS Load, 5 bytes): station_count = 0x0110 (272 LE), util = 128 (~50%), cap = 0
        // IE 54 (Mobility Domain, 3 bytes) -> 802.11r
        // IE 70 (RM Enabled Capabilities, 5 bytes) -> 802.11k
        // IE 127 (Extended Capabilities, 3 bytes): byte 2 bit 3 (0x08) -> 802.11v
        // Trailing IE 221 with truncated length 40 (> remaining bytes) -> safe stop
        let rawBytes: [UInt8] = [
            11, 5, 0x10, 0x01, 128, 0x00, 0x00,
            54, 3, 0xAA, 0xBB, 0x01,
            70, 5, 0x73, 0x00, 0x00, 0x00, 0x00,
            127, 3, 0x00, 0x00, 0x08,
            221, 40, 0x00, 0x50, 0xF2,
        ]
        var row: [String: Any] = [:]
        decodeBeaconIEs(Data(rawBytes), into: &row)

        XCTAssertEqual(row["bss_station_count"] as? Int, 272)
        XCTAssertEqual(row["bss_load_pct"] as? Int, 50)
        XCTAssertEqual(row["supports_802_11r"] as? Bool, true)
        XCTAssertEqual(row["supports_802_11k"] as? Bool, true)
        XCTAssertEqual(row["supports_802_11v"] as? Bool, true)

        // Short BSS Load (<3 bytes) and ExtCap without bit 19 must abstain cleanly.
        let negativeBytes: [UInt8] = [
            11, 2, 0x05, 0x00,
            127, 3, 0xFF, 0xFF, 0xF7,
            11,  // trailing lone ID without length byte
        ]
        var emptyRow: [String: Any] = [:]
        decodeBeaconIEs(Data(negativeBytes), into: &emptyRow)
        XCTAssertNil(emptyRow["bss_station_count"])
        XCTAssertNil(emptyRow["bss_load_pct"])
        XCTAssertNil(emptyRow["supports_802_11v"])
    }

    func testSweepStaleHelperTempFilesRemovesOnlyExpiredMatchingPrefixes() throws {
        let fm = FileManager.default
        let staleScan = tempDir.appendingPathComponent("diting-scan-stale.json")
        let freshScan = tempDir.appendingPathComponent("diting-scan-fresh.json")
        let staleUnrelated = tempDir.appendingPathComponent("other-tool-stale.json")

        for url in [staleScan, freshScan, staleUnrelated] {
            try Data("{}".utf8).write(to: url)
        }
        let tenMinutesAgo = Date().addingTimeInterval(-600)
        try fm.setAttributes([.modificationDate: tenMinutesAgo], ofItemAtPath: staleScan.path)
        try fm.setAttributes([.modificationDate: tenMinutesAgo], ofItemAtPath: staleUnrelated.path)

        sweepStaleHelperTempFiles(
            prefixes: ["diting-scan-", "diting-conn-"],
            maxAge: 300,
            directory: tempDir.path
        )

        XCTAssertFalse(fm.fileExists(atPath: staleScan.path))
        XCTAssertTrue(fm.fileExists(atPath: freshScan.path))
        XCTAssertTrue(fm.fileExists(atPath: staleUnrelated.path))
    }

    func testAcquireMenuBarSingleInstanceLockBlocksSecondLockUntilClosed() {
        let fd1 = acquireMenuBarSingleInstanceLock()
        XCTAssertNotNil(fd1)
        defer {
            if let fd1, fd1 >= 0 {
                close(fd1)
            }
        }

        // A second non-blocking flock on the same file in-process / cross-FD must return nil.
        XCTAssertNil(acquireMenuBarSingleInstanceLock())

        if let fd1 {
            close(fd1)
        }
        // Re-acquiring after closing the lock FD must succeed.
        let fd2 = acquireMenuBarSingleInstanceLock()
        XCTAssertNotNil(fd2)
        if let fd2 {
            close(fd2)
        }
    }

    func testAssociateExitCodeMappingMatchesPythonContract() {
        XCTAssertEqual(associateExitCode(forJSONCode: "enterprise_unsupported"), 5)
        XCTAssertEqual(associateExitCode(forJSONCode: "cancelled"), 6)
        XCTAssertEqual(associateExitCode(forJSONCode: "auth_failed"), 7)
        XCTAssertEqual(associateExitCode(forJSONCode: "ssid_not_found"), 8)
        XCTAssertEqual(associateExitCode(forJSONCode: "unknown"), 2)
        XCTAssertEqual(associateExitCode(forJSONCode: nil), 2)
    }

    func testApplyRequestedDownscalePreservesAspectRatioAndSkipsUpscale() throws {
        let space = CGColorSpaceCreateDeviceRGB()
        let ctx = try XCTUnwrap(
            CGContext(
                data: nil,
                width: 1920,
                height: 1080,
                bitsPerComponent: 8,
                bytesPerRow: 0,
                space: space,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            )
        )
        let source = try XCTUnwrap(ctx.makeImage())

        // 16:9 image fitted into 640x480 box must preserve 16:9 -> 640x360.
        let downscaled = applyRequestedDownscale(source, wantW: 640, wantH: 480)
        XCTAssertEqual(downscaled.width, 640)
        XCTAssertEqual(downscaled.height, 360)

        // Larger target bounds must never upscale the frame.
        let unscaled = applyRequestedDownscale(source, wantW: 3840, wantH: 2160)
        XCTAssertEqual(unscaled.width, 1920)
        XCTAssertEqual(unscaled.height, 1080)

        // Nil dimensions return the source image untouched.
        let untouched = applyRequestedDownscale(source, wantW: nil, wantH: nil)
        XCTAssertEqual(untouched.width, 1920)
        XCTAssertEqual(untouched.height, 1080)
    }

    func testParseNotifyArgsDetectHelperLangAndGuiArgFiltering() {
        let parsed = parseNotifyArgs([
            "--title", "diting alert",
            "--subtitle", "Home router · 240 ms",
            "--ignored",
            "--body", "Line 1\nLine 2",
            "--id", "diting.alert.connectivity",
            "--user-info", "{\"drawer\":\"history\",\"category\":\"network\",\"count\":2,\"urgent\":true}",
        ])
        XCTAssertEqual(parsed.title, "diting alert")
        XCTAssertEqual(parsed.subtitle, "Home router · 240 ms")
        XCTAssertEqual(parsed.body, "Line 1\nLine 2")
        XCTAssertEqual(parsed.identifier, "diting.alert.connectivity")
        let decodedInfo = decodeNotifyUserInfo(parsed.userInfoJSON)
        XCTAssertEqual(decodedInfo["drawer"], "history")
        XCTAssertEqual(decodedInfo["category"], "network")
        XCTAssertEqual(decodedInfo["count"], "2")
        XCTAssertEqual(decodedInfo["urgent"], "true")
        XCTAssertEqual(decodeNotifyUserInfo("not-json"), [:])
        XCTAssertEqual(decodeNotifyUserInfo(""), [:])

        let emptyParsed = parseNotifyArgs(["--title"])
        XCTAssertEqual(emptyParsed.title, "")
        XCTAssertEqual(emptyParsed.body, "")

        setenv("DITING_LANG", "zh_CN.UTF-8", 1)
        XCTAssertEqual(detectHelperLang(), .zh)
        XCTAssertTrue(HelperStrings(lang: .zh).title.contains("谛听"))

        setenv("DITING_LANG", "en_US.UTF-8", 1)
        XCTAssertEqual(detectHelperLang(), .en)
        XCTAssertTrue(HelperStrings(lang: .en).title.contains("diting"))

        XCTAssertEqual(
            stripLaunchServicesProcessSerialArgs(["/Applications/diting.app", "-psn_0_4242", "scan"]),
            ["scan"]
        )
        XCTAssertNil(
            firstUnknownGUIArg(["--menubar", "--setup", "-AppleLanguages", "(zh-Hans)", "-NSTreatUnknownArgumentsAsOpen", "NO"])
        )
        XCTAssertEqual(firstUnknownGUIArg(["--menubar", "bogus-subcommand"]), "bogus-subcommand")
    }
}
