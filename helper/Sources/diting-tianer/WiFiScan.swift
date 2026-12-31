// CoreWLAN scan subcommand (`diting-tianer scan`).

import Cocoa
import CoreLocation
import CoreWLAN
import Foundation

// ---------------------------------------------------------------------
// CLI mode: scan
// ---------------------------------------------------------------------

/// Drives the location-authorization handshake and performs the
/// CoreWLAN scan inside the libdispatch main queue context. macOS 14.4+
/// (and tighter on 26) gates CWNetwork.ssid / .bssid behind being a
/// *registered* CoreLocation consumer, not just an *authorized* one.
/// Registration only completes after `locationd` calls back via the
/// main dispatch queue — meaning we need a running dispatch main loop
/// (not just a one-shot `Thread.sleep` or `RunLoop.run(mode:before:)`,
/// both of which leave libdispatch callbacks un-pumped on a short-lived
/// CLI subprocess).
///
/// Same pattern as `runBluetoothStatusProbe`: hand control to
/// `dispatchMain()`, do real work inside the delegate callback, exit
/// when done. Anything that needs to happen after registration
/// completes runs inside `performScanAndExit()`, which is invoked
/// either from `locationManagerDidChangeAuthorization` (the fast path
/// when TCC.db already has a grant) or from a 2-second fallback timer
/// (so a hard-denied or missing grant still produces an exit and not
/// a hang).
final class ScanWorker: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var done = false

    private var proceeded = false

    func start() {
        // Assigning the delegate makes locationd deliver the SETTLED
        // authorization through the callback WITHOUT prompting (the same
        // trick `location-status` uses). We register the CoreLocation
        // consumer and scan only once we KNOW the bundle is authorized; for
        // any other status we emit a redacted scan rather than firing a TCC
        // prompt. Prompting is the GUI helper's job — one dialog — never the
        // scan's: `scan` runs on EVERY poll tick, so prompting here re-popped
        // the Location dialog on every tick while the grant was still
        // notDetermined (e.g. a freshly-rebuilt cdhash, or an audit run).
        manager.delegate = self
        // Fallback: if no settled status arrives (genuinely notDetermined),
        // proceed anyway → redacted, still no prompt. The window also covers
        // the CoreLocation registration lag for an authorized bundle.
        DispatchQueue.main.asyncAfter(deadline: .now() + 4.0) { [weak self] in
            self?.proceed()
        }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        // A first `.notDetermined` may precede the settled status — wait for
        // it (the fallback timer reads the property directly if nothing else
        // settles). Never call requestWhenInUseAuthorization from here.
        if manager.authorizationStatus == .notDetermined { return }
        proceed()
    }

    // Pre-Catalina spelling — macOS picks one of the two delegate
    // entry points based on SDK target.
    func locationManager(_ manager: CLLocationManager,
                         didChangeAuthorization status: CLAuthorizationStatus) {
        if status == .notDetermined { return }
        proceed()
    }

    /// Decide what to do once the authorization has settled (or the fallback
    /// fired). Authorized → register the consumer + scan exactly as before;
    /// anything else → redacted scan, NO prompt.
    private func proceed() {
        guard !proceeded, !done else { return }
        proceeded = true
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse:
            // Already granted: requestWhenInUseAuthorization is a no-op that
            // does NOT prompt. Keep it + startUpdatingLocation to finish
            // CoreLocation registration, then run the scan-with-retry (warm
            // state returns on attempt 0 in ~0.2 s; cold state takes a few
            // 500 ms retries while registration lands).
            manager.requestWhenInUseAuthorization()
            manager.startUpdatingLocation()
            attemptScan(attempt: 0)
        default:
            // notDetermined (grant still pending) / denied / restricted:
            // emit a redacted scan without ever prompting.
            emitCurrentScan(force: true)
        }
    }

    private func attemptScan(attempt: Int) {
        guard !done else { return }
        if attempt >= 6 {
            // Out of retries; emit whatever the last scan returned
            // even if redacted. Caller can then surface a "permission
            // missing" hint rather than hanging forever.
            emitCurrentScan(force: true)
            return
        }

        let client = CWWiFiClient.shared()
        guard let iface = client.interface() else {
            done = true
            emitError("no Wi-Fi interface")
        }
        let networks: Set<CWNetwork>
        do {
            networks = try iface.scanForNetworks(withName: nil)
        } catch {
            done = true
            emitError("scan failed: \(error.localizedDescription)")
        }
        latestScan = networks
        latestIface = iface
        // Count rows with bssid populated. Any non-zero count means
        // CoreLocation registration completed and CoreWLAN unredacted
        // — we can ship this result immediately. Zero unredacted rows
        // with a non-empty scan means we got the scan but Location is
        // still gated; retry after a short delay to let registration
        // catch up.
        let unredactedCount = networks.filter { $0.bssid != nil }.count
        if unredactedCount > 0 || networks.isEmpty {
            // Empty networks also short-circuits — there's nothing to
            // unredact anyway (e.g. radio off), and retrying won't
            // change that.
            emitCurrentScan(force: false)
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            self?.attemptScan(attempt: attempt + 1)
        }
    }

    private var latestScan: Set<CWNetwork> = []
    private var latestIface: CWInterface?

    private func emitCurrentScan(force: Bool) {
        guard !done else { return }
        done = true

        // If the early-exit (denied / restricted) path got here
        // before any scan ran, do one last scan attempt so the
        // caller still gets a structured response (with redacted
        // rows). Saves a special-case error code at the caller.
        if latestIface == nil {
            let client = CWWiFiClient.shared()
            guard let iface = client.interface() else {
                emitError("no Wi-Fi interface")
            }
            do {
                latestScan = try iface.scanForNetworks(withName: nil)
            } catch {
                emitError("scan failed: \(error.localizedDescription)")
            }
            latestIface = iface
        }
        _ = force  // suppressed-unused for future plumbing

        guard let iface = latestIface else {
            emitError("no Wi-Fi interface")
        }

        let timestamp = ISO8601DateFormatter().string(from: Date())
        var out: [[String: Any]] = []
        for net in latestScan {
            var row: [String: Any] = [:]
            if let s = net.ssid { row["ssid"] = s }
            if let b = net.bssid { row["bssid"] = b }
            if let cc = net.countryCode { row["country_code"] = cc }
            row["rssi_dbm"] = net.rssiValue
            row["noise_dbm"] = net.noiseMeasurement
            if let ch = net.wlanChannel {
                row["channel"] = ch.channelNumber
                row["channel_width_raw"] = ch.channelWidth.rawValue
                row["channel_band_raw"] = ch.channelBand.rawValue
            }
            row["security_raw"] = sampleSecurity(net)
            // Schema-3 (v0.7.0+) IE parsing. CoreWLAN exposes the raw
            // beacon information-element data via informationElementData;
            // we walk the Element ID / length tuples to surface the few
            // bits diagnostics actually want. Each field is emitted only
            // when the corresponding IE is present, so v2 consumers (or
            // a partial scan with no IEs) keep the existing keyset.
            if let ieData = net.informationElementData {
                decodeBeaconIEs(ieData, into: &row)
            }
            out.append(row)
        }

        let ifaceMeta = buildInterfaceMeta(iface)

        let payload: [String: Any] = [
            "schema": 3,
            "interface": ifaceMeta,
            "timestamp": timestamp,
            "networks": out,
        ]
        do {
            let data = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
            // When invoked via the LaunchServices outer/inner split,
            // the inner writes its JSON to a temp file that the outer
            // then relays to stdout. Otherwise (legacy direct stdout
            // path, kept for the disclaim-still-works case) write
            // directly to stdout.
            if let outPath = ProcessInfo.processInfo.environment["DITING_SCAN_OUT"] {
                let url = URL(fileURLWithPath: outPath)
                try data.write(to: url, options: .atomic)
                exit(0)
            }
            FileHandle.standardOutput.write(data)
            FileHandle.standardOutput.write("\n".data(using: .utf8)!)
            exit(0)
        } catch {
            emitError("json encode failed: \(error.localizedDescription)")
        }
    }
}

// Global reference: dispatchMain() never returns, but we need the
// worker (and its CLLocationManager) to outlive the call site. A
// global keeps it pinned for the lifetime of the process.
private var g_scanWorker: ScanWorker?

func runScanAndDumpJSON() -> Never {
    // macOS 14.4+ (and tighter on 26) gates CWNetwork.ssid / .bssid
    // behind Location Services at the calling process level. Three
    // things have to be true at scanForNetworks time:
    //
    //   1. The TCC subject seen by macOS is the helper bundle (not
    //      the terminal that launched us). Inherited responsibility
    //      from Terminal → diting → diting-tianer breaks this on
    //      macOS 26 — tccd attributes the request to Terminal,
    //      which has no NSLocationUsageDescription, and CWNetwork
    //      redacts ssid / bssid silently. Fix: disclaim our parent
    //      so we become our own responsible process. Same hop the
    //      ble-scan subcommand has done since v0.5.0.
    //
    //   2. The process is a *registered* CoreLocation consumer at
    //      the moment scanForNetworks runs — meaning a
    //      CLLocationManager exists AND its delegate has received
    //      `didChangeAuthorization` from locationd. The earlier
    //      v1.0.3 / v1.0.6 attempts used `Thread.sleep` then
    //      `RunLoop.run(mode:before:)` — neither reliably pumps the
    //      libdispatch main queue the delegate callback rides on
    //      inside a short-lived CLI subprocess. The fix is to drive
    //      everything from inside `dispatchMain()` — same pattern
    //      as the bluetooth-status probe — so libdispatch's main
    //      queue is fully active during the auth handshake AND the
    //      scan call.
    //
    //   3. The CLLocationManager reference stays alive across the
    //      scanForNetworks call. The global g_scanWorker pins it
    //      for the lifetime of the process.
    //
    // The earlier code comment claiming CoreLocation was "more
    // lenient" than CoreBluetooth was wrong; CoreWLAN on macOS 26
    // enforces all three. v1.0.6 implemented (1) and partially (2)
    // but the run-loop pump it used didn't actually drive the
    // libdispatch handshake — scans only appeared to work when a
    // GUI bundle had recently run and warmed the system caches.
    // This v1.0.7 implementation uses dispatchMain() so registration
    // completes reliably from cold.
    // Two code paths share this function:
    //
    //   A. CLI subprocess from Python (no DITING_SCAN_VIA_LAUNCH env):
    //      Re-launch ourselves via `open` so the new instance is
    //      bona fide LaunchServices-attributed, then read its result
    //      file. On macOS 26 this is the only way to get a CLI scan
    //      that sees the bundle's Location grant — direct-exec
    //      binaries (even when in the bundle's Contents/MacOS/) are
    //      not attributed to the bundle and CLLocationManager.
    //      authorizationStatus stays at .notDetermined no matter
    //      what NSApp / dispatchMain / disclaim trick we try.
    //      Empirically verified 2026-05-13.
    //
    //   B. LaunchServices-launched child (DITING_SCAN_VIA_LAUNCH=1):
    //      Run the actual scan inside an NSApp context where TCC
    //      attribution works, write JSON to the path in
    //      DITING_SCAN_OUT, exit.
    if ProcessInfo.processInfo.environment["DITING_SCAN_VIA_LAUNCH"] == "1" {
        runScanViaLaunchInner()
    }
    runScanViaLaunchOuter()
}

/// Sweep orphaned helper temp files older than `maxAge` seconds from previous
/// hard-killed runs. Best-effort; ignores all filesystem errors.
func sweepStaleHelperTempFiles(
    prefixes: [String],
    maxAge: TimeInterval = 300,
    directory: String = NSTemporaryDirectory()
) {
    let tmpDir = directory
    let fm = FileManager.default
    guard let entries = try? fm.contentsOfDirectory(atPath: tmpDir) else { return }
    let cutoff = Date().addingTimeInterval(-maxAge)
    for name in entries where prefixes.contains(where: { name.hasPrefix($0) }) {
        let full = (tmpDir as NSString).appendingPathComponent(name)
        if let attrs = try? fm.attributesOfItem(atPath: full),
           let mtime = attrs[.modificationDate] as? Date,
           mtime < cutoff {
            try? fm.removeItem(atPath: full)
        }
    }
}

/// Run a `/usr/bin/open -W ...` launch task while trapping SIGTERM so a parent
/// timeout terminates `/usr/bin/open` and unlinks temporary handoff files
/// before exiting 143.
func runLaunchTaskWithSignalCleanup(_ task: Process, cleanupPaths: [String]) throws {
    signal(SIGTERM, SIG_IGN)
    let termSource = DispatchSource.makeSignalSource(
        signal: SIGTERM,
        queue: .global(qos: .userInitiated)
    )
    termSource.setEventHandler {
        if task.isRunning {
            task.terminate()
        }
        for path in cleanupPaths {
            try? FileManager.default.removeItem(atPath: path)
        }
        _exit(143)
    }
    termSource.resume()
    defer {
        termSource.cancel()
        signal(SIGTERM, SIG_DFL)
    }
    try task.run()
    task.waitUntilExit()
}

/// Outer half: spawns the bundle via `open` so the inner half runs
/// LaunchServices-attributed. Reads the inner's JSON output back from
/// a temp file, writes it to our own stdout, exits. Python sees this
/// process as the one it subprocess'd — no protocol change required.
private func runScanViaLaunchOuter() -> Never {
    sweepStaleHelperTempFiles(prefixes: ["diting-scan-", "diting-conn-", "diting-assoc-"])
    let outPath = NSTemporaryDirectory() + "diting-scan-\(UUID().uuidString).json"
    let bundlePath = Bundle.main.bundlePath

    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    task.arguments = [
        "-W",                                  // wait for app to exit
        "-g",                                  // do not bring to front
        "-n",                                  // isolate from concurrent bundle instances
        "-a", bundlePath,                      // target bundle
        "--env", "DITING_SCAN_VIA_LAUNCH=1",
        "--env", "DITING_SCAN_OUT=\(outPath)",
        "--args", "scan",                      // pass through scan arg
    ]
    do {
        try runLaunchTaskWithSignalCleanup(task, cleanupPaths: [outPath])
    } catch {
        try? FileManager.default.removeItem(atPath: outPath)
        emitError("scan-via-launch spawn failed: \(error.localizedDescription)")
    }

    guard let data = try? Data(contentsOf: URL(fileURLWithPath: outPath)) else {
        emitError("scan-via-launch produced no output at \(outPath)")
    }
    FileHandle.standardOutput.write(data)
    if data.last != UInt8(ascii: "\n") {
        FileHandle.standardOutput.write("\n".data(using: .utf8)!)
    }
    try? FileManager.default.removeItem(atPath: outPath)
    // `/usr/bin/open -W` always returns 0 for LaunchServices apps; propagate
    // inner `emitError` payloads as exit code 2 + stderr so callers don't
    // mistake a failed scan/connection for an empty result.
    if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let err = obj["error"] as? String, !err.isEmpty {
        FileHandle.standardError.write("\(err)\n".data(using: .utf8)!)
        exit(2)
    }
    exit(task.terminationStatus)
}

/// Inner half: runs as a LaunchServices-launched bundle instance.
/// Initialises an NSApp + CLLocationManager + the scan-with-retry
/// worker, writes JSON to DITING_SCAN_OUT, exits.
private func runScanViaLaunchInner() -> Never {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)

    let worker = ScanWorker()
    g_scanWorker = worker
    worker.start()
    app.run()
    exit(0)  // unreachable; worker exits the process via exit(0)
}

// ---------------------------------------------------------------------
// CLI mode: connection (fast current-association identity without scan)
// ---------------------------------------------------------------------

private func buildInterfaceMeta(_ iface: CWInterface) -> [String: Any] {
    var ifaceMeta: [String: Any] = ["name": iface.interfaceName ?? "?"]
    if let s = iface.ssid() { ifaceMeta["ssid"] = s }
    if let b = iface.bssid() { ifaceMeta["bssid"] = b }
    if let ch = iface.wlanChannel() { ifaceMeta["channel"] = ch.channelNumber }
    if let cc = iface.countryCode() { ifaceMeta["country_code"] = cc }
    if let hw = iface.hardwareAddress() { ifaceMeta["hardware_address"] = hw }
    return ifaceMeta
}

final class ConnectionWorker: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var done = false
    private var proceeded = false

    func start() {
        manager.delegate = self
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in
            self?.proceed()
        }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .notDetermined { return }
        proceed()
    }

    func locationManager(_ manager: CLLocationManager,
                         didChangeAuthorization status: CLAuthorizationStatus) {
        if status == .notDetermined { return }
        proceed()
    }

    private func proceed() {
        guard !proceeded, !done else { return }
        proceeded = true
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse:
            manager.requestWhenInUseAuthorization()
            manager.startUpdatingLocation()
            attemptRead(attempt: 0)
        default:
            emitCurrentConnection()
        }
    }

    private static func isInterfaceAssociated(_ iface: CWInterface) -> Bool {
        if !iface.powerOn() { return false }
        guard iface.wlanChannel() != nil else { return false }
        if let s = iface.ssid(), !s.isEmpty { return true }
        if let b = iface.bssid(), !b.isEmpty { return true }
        let rssi = iface.rssiValue()
        if rssi < 0 && rssi >= -110 { return true }
        if iface.activePHYMode() != .modeNone { return true }
        if iface.transmitRate() > 0 { return true }
        return false
    }

    private func attemptRead(attempt: Int) {
        guard !done else { return }
        let client = CWWiFiClient.shared()
        guard let iface = client.interface() else {
            done = true
            emitError("no Wi-Fi interface")
        }
        // Not associated or already unredacted or out of retries: emit immediately.
        if !Self.isInterfaceAssociated(iface) || iface.bssid() != nil || attempt >= 6 {
            emitCurrentConnection(iface: iface)
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            self?.attemptRead(attempt: attempt + 1)
        }
    }

    private func emitCurrentConnection(iface providedIface: CWInterface? = nil) {
        guard !done else { return }
        done = true
        guard let iface = providedIface ?? CWWiFiClient.shared().interface() else {
            emitError("no Wi-Fi interface")
        }
        let timestamp = ISO8601DateFormatter().string(from: Date())
        let payload: [String: Any] = [
            "schema": 1,
            "associated": Self.isInterfaceAssociated(iface),
            "interface": buildInterfaceMeta(iface),
            "timestamp": timestamp,
        ]
        do {
            let data = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
            if let outPath = ProcessInfo.processInfo.environment["DITING_CONN_OUT"] {
                let url = URL(fileURLWithPath: outPath)
                try data.write(to: url, options: .atomic)
                exit(0)
            }
            FileHandle.standardOutput.write(data)
            FileHandle.standardOutput.write("\n".data(using: .utf8)!)
            exit(0)
        } catch {
            emitError("json encode failed: \(error.localizedDescription)")
        }
    }
}

private var g_connectionWorker: ConnectionWorker?

func runConnectionAndDumpJSON() -> Never {
    if ProcessInfo.processInfo.environment["DITING_CONN_VIA_LAUNCH"] == "1" {
        runConnectionViaLaunchInner()
    }
    runConnectionViaLaunchOuter()
}

private func runConnectionViaLaunchOuter() -> Never {
    sweepStaleHelperTempFiles(prefixes: ["diting-scan-", "diting-conn-", "diting-assoc-"])
    let outPath = NSTemporaryDirectory() + "diting-conn-\(UUID().uuidString).json"
    let bundlePath = Bundle.main.bundlePath

    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    task.arguments = [
        "-W",
        "-g",
        "-n",
        "-a", bundlePath,
        "--env", "DITING_CONN_VIA_LAUNCH=1",
        "--env", "DITING_CONN_OUT=\(outPath)",
        "--args", "connection",
    ]
    do {
        try runLaunchTaskWithSignalCleanup(task, cleanupPaths: [outPath])
    } catch {
        try? FileManager.default.removeItem(atPath: outPath)
        emitError("connection-via-launch spawn failed: \(error.localizedDescription)")
    }

    guard let data = try? Data(contentsOf: URL(fileURLWithPath: outPath)) else {
        emitError("connection-via-launch produced no output at \(outPath)")
    }
    FileHandle.standardOutput.write(data)
    if data.last != UInt8(ascii: "\n") {
        FileHandle.standardOutput.write("\n".data(using: .utf8)!)
    }
    try? FileManager.default.removeItem(atPath: outPath)
    // `/usr/bin/open -W` always returns 0 for LaunchServices apps; propagate
    // inner `emitError` payloads as exit code 2 + stderr so callers don't
    // mistake a failed scan/connection for an empty result.
    if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let err = obj["error"] as? String, !err.isEmpty {
        FileHandle.standardError.write("\(err)\n".data(using: .utf8)!)
        exit(2)
    }
    exit(task.terminationStatus)
}

private func runConnectionViaLaunchInner() -> Never {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)

    let worker = ConnectionWorker()
    g_connectionWorker = worker
    worker.start()
    app.run()
    exit(0)
}

// Decode the few beacon information elements diagnostics-grade
// callers care about: BSS Load (utilisation / station count), 802.11k
// (Radio Measurement Enabled Capabilities), 802.11r (Mobility Domain),
// and 802.11v (Extended Capabilities bit 19, BSS Transition). We walk
// the IE buffer as raw <id, length, payload> tuples; defensive against
// truncated payloads, since CoreWLAN occasionally hands back a buffer
// whose advertised length runs past the data end on certain APs.
func decodeBeaconIEs(_ data: Data, into row: inout [String: Any]) {
    var i = 0
    let bytes = [UInt8](data)
    while i + 2 <= bytes.count {
        let id = bytes[i]
        let length = Int(bytes[i + 1])
        let start = i + 2
        let end = start + length
        if end > bytes.count { break }
        let payload = Array(bytes[start..<end])
        switch id {
        case 11:
            // BSS Load — five bytes in the standard form.
            //   bytes 0-1: station_count (uint16, little-endian)
            //   byte    2: channel_utilisation (0..255 → 0..100%)
            //   bytes 3-4: available_admission_capacity (we ignore)
            if payload.count >= 3 {
                let stationCount = Int(payload[0]) | (Int(payload[1]) << 8)
                let utilByte = Int(payload[2])
                // Channel utilisation is reported as a value in
                // 0..255 representing the fraction of time the AP
                // observed the medium busy. Convert to a 0..100%
                // integer: percent = round(byte * 100 / 255).
                let pct = (utilByte * 100 + 127) / 255
                row["bss_load_pct"] = pct
                row["bss_station_count"] = stationCount
            }
        case 54:
            // Mobility Domain IE — presence alone signals 802.11r.
            row["supports_802_11r"] = true
        case 70:
            // RM Enabled Capabilities IE — its presence signals
            // 802.11k support (any of the radio-measurement bits).
            row["supports_802_11k"] = true
        case 127:
            // Extended Capabilities IE — bit 19 (3rd byte, bit 3
            // counting from LSB of byte 2 in 0-indexed terms) is
            // BSS Transition Management, the 802.11v feature most
            // commonly meant by "supports v".
            // Bits are indexed from LSB of byte 0.
            //   bit 19 → byte index 2 (19 / 8), bit position 3.
            if payload.count >= 3 {
                let byte2 = payload[2]
                if (byte2 & (1 << 3)) != 0 {
                    row["supports_802_11v"] = true
                }
            }
        default:
            break
        }
        i = end
    }
}

// CWNetwork.security is a method on CWInterface, not CWNetwork. Pull
// the security level via supportsSecurity for the common modes; on
// older macOS some constants may be unavailable. Best-effort.
func sampleSecurity(_ net: CWNetwork) -> Int {
    // Check strongest cipher first so WPA2/WPA3 transitional APs report WPA3
    // rather than matching the weaker WPA2 fallback.
    let candidates: [CWSecurity] = [
        .wpa3Enterprise, .wpa3Personal,
        .wpa2Enterprise, .wpa2Personal,
        .wpaEnterprise, .wpaPersonal,
        .WEP, .none,
    ]
    for s in candidates where net.supportsSecurity(s) {
        return s.rawValue
    }
    return -1
}

func emitError(_ message: String) -> Never {
    let payload: [String: Any] = ["error": message]
    if let data = try? JSONSerialization.data(withJSONObject: payload) {
        let env = ProcessInfo.processInfo.environment
        if let outPath = env["DITING_SCAN_OUT"] ?? env["DITING_CONN_OUT"] {
            try? data.write(to: URL(fileURLWithPath: outPath), options: .atomic)
        }
        FileHandle.standardError.write(data)
        FileHandle.standardError.write("\n".data(using: .utf8)!)
    }
    exit(2)
}

