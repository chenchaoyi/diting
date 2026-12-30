// CoreWLAN association + Keychain + AppKit password sheet (`associate`).

import Cocoa
import CoreLocation
import CoreWLAN
import Foundation
import LocalAuthentication
import Security

// ---------------------------------------------------------------------
// `associate` subcommand
//
// Drives a CoreWLAN association to a user-selected SSID, called by
// the Python TUI's WifiDetailScreen `j` binding. Same outer / inner
// LaunchServices split as `scan` and `notify`: CoreWLAN association
// to a CWNetwork needs the bundle's Location TCC grant, which a
// directly-exec'd subprocess cannot inherit on macOS 26.
//
//   Outer (no DITING_ASSOC_VIA_LAUNCH env): parses argv, rejects
//   `--password` (the password protocol is stdin-only — a `ps` view
//   must never see secrets). Drains stdin into a 0600 temp file if
//   non-empty so a piped password reaches the inner without
//   crossing argv or env. Spawns the inner via `open`, waits, copies
//   the result JSON written to DITING_ASSOC_OUT onto our own stdout,
//   exits with the inner's status.
//
//   Inner (DITING_ASSOC_VIA_LAUNCH=1): activation-policy `.accessory`
//   (no dock icon flash); runs an AssociateWorker on the
//   dispatchMain queue that registers CoreLocation, performs a
//   CoreWLAN scan to locate the SSID, refuses Enterprise / 802.1X
//   with code `enterprise_unsupported`, calls
//   `CWInterface.associate(toNetwork:password:nil error:)` for the
//   open-or-Keychain fast path, and falls back to an NSAlert with
//   an NSSecureTextField + Remember-this-network checkbox when the
//   nil-password attempt fails on a secured network. Writes a JSON
//   status to DITING_ASSOC_OUT, exits.
//
// Exit codes:
//   0 ok
//   2 unexpected (no Wi-Fi interface, JSON encode failure, spawn fail)
//   5 enterprise_unsupported
//   6 user cancelled the AppKit sheet
//   7 auth_failed (CWInterface.associate threw)
//   8 ssid_not_found (SSID absent from a fresh scan)
//   64 bad args (--password on argv, missing --ssid)
//
// We deliberately do NOT call `iface.disassociate()` first.
// `CWInterface.associate(toNetwork:password:error:)` drives the L2
// transition itself, which is the minimum-window path. Per the
// design's D7 ("Lossless / hitless cross-SSID switching is
// explicitly not a goal"), the user has already consented in the
// TUI's JoinConfirmScreen to the 2-5 s gap.
// ---------------------------------------------------------------------

private enum AssociateEnv {
    static let viaLaunch = "DITING_ASSOC_VIA_LAUNCH"
    static let ssid      = "DITING_ASSOC_SSID"
    static let bssid     = "DITING_ASSOC_BSSID"
    static let pwFile    = "DITING_ASSOC_PW_FILE"
    static let outFile   = "DITING_ASSOC_OUT"
}

func runAssociateAndExit(args: [String]) -> Never {
    if ProcessInfo.processInfo.environment[AssociateEnv.viaLaunch] == "1" {
        runAssociateInner()
    }
    runAssociateOuter(args: args)
}

private func runAssociateOuter(args: [String]) -> Never {
    var ssid: String?
    var bssid: String?
    var i = 0
    while i < args.count {
        let a = args[i]
        if a == "--ssid" && i + 1 < args.count {
            ssid = args[i + 1]; i += 2
        } else if a == "--bssid" && i + 1 < args.count {
            bssid = args[i + 1]; i += 2
        } else if a == "--password" || a.hasPrefix("--password=") {
            emitAssociateOuterError(
                message: "--password is not accepted; pipe the password via stdin",
                code: "bad_args",
                exitCode: 64
            )
        } else {
            i += 1
        }
    }
    guard let targetSSID = ssid, !targetSSID.isEmpty else {
        emitAssociateOuterError(
            message: "--ssid <SSID> required",
            code: "bad_args",
            exitCode: 64
        )
    }

    // Drain stdin. Strip a single trailing newline so `echo "$pw"`
    // and `printf %s "$pw"` both work cleanly. Non-empty stdin
    // becomes a 0600 temp file the inner reads and immediately
    // deletes; argv and env are visible to `ps eww` and must not
    // carry secrets.
    var stdinData = FileHandle.standardInput.readDataToEndOfFile()
    if !stdinData.isEmpty, stdinData.last == 0x0a {
        stdinData.removeLast()
    }
    var pwFile: String? = nil
    if !stdinData.isEmpty {
        let path = NSTemporaryDirectory() + "diting-assoc-pw-\(UUID().uuidString)"
        let ok = FileManager.default.createFile(
            atPath: path,
            contents: stdinData,
            attributes: [.posixPermissions: NSNumber(value: 0o600)]
        )
        stdinData.resetBytes(in: 0..<stdinData.count)
        guard ok else {
            emitAssociateOuterError(
                message: "failed to stage piped password file",
                code: "unknown",
                exitCode: 2
            )
        }
        pwFile = path
    } else {
        stdinData.resetBytes(in: 0..<stdinData.count)
    }

    sweepStaleHelperTempFiles(prefixes: ["diting-scan-", "diting-conn-", "diting-assoc-"])
    let outPath = NSTemporaryDirectory() + "diting-assoc-out-\(UUID().uuidString).json"
    let bundlePath = Bundle.main.bundlePath
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    var taskArgs: [String] = [
        "-W",                                  // wait for app to exit
        "-g",                                  // do not bring to front
                                               // (LSUIElement=true means
                                               // the bundle has no Dock
                                               // presence; without -g,
                                               // `open` tries to fg an
                                               // app it can't fg and
                                               // returns early without
                                               // propagating --env /
                                               // --args. The sheet path
                                               // calls
                                               // NSApp.activate(...) on
                                               // its own when needed.)
        "-n",                                  // force a new instance —
                                               // if a stale bundle copy
                                               // is already running it
                                               // would otherwise absorb
                                               // the --args / --env and
                                               // our inner would never
                                               // run.
        "-a", bundlePath,                      // target bundle
        "--env", "\(AssociateEnv.viaLaunch)=1",
        "--env", "\(AssociateEnv.ssid)=\(targetSSID)",
        "--env", "\(AssociateEnv.outFile)=\(outPath)",
    ]
    if let b = bssid {
        taskArgs += ["--env", "\(AssociateEnv.bssid)=\(b)"]
    }
    if let pwf = pwFile {
        taskArgs += ["--env", "\(AssociateEnv.pwFile)=\(pwf)"]
    }
    // Propagate terminal locale override (`--lang zh` / `DITING_LANG=zh`)
    // across LaunchServices so the AppKit password sheet & Keychain prompt
    // match the user's chosen language instead of system locale.
    if let lang = ProcessInfo.processInfo.environment["DITING_LANG"], !lang.isEmpty {
        taskArgs += ["--env", "DITING_LANG=\(lang)"]
    }
    taskArgs += ["--args", "associate"]
    task.arguments = taskArgs
    var cleanupPaths = [outPath]
    if let pwf = pwFile { cleanupPaths.append(pwf) }
    do {
        try runLaunchTaskWithSignalCleanup(task, cleanupPaths: cleanupPaths)
    } catch {
        for path in cleanupPaths { try? FileManager.default.removeItem(atPath: path) }
        emitAssociateOuterError(
            message: "associate-via-launch spawn failed: \(error.localizedDescription)",
            code: "unknown",
            exitCode: 2
        )
    }
    if let pwf = pwFile { try? FileManager.default.removeItem(atPath: pwf) }

    if let data = try? Data(contentsOf: URL(fileURLWithPath: outPath)) {
        FileHandle.standardOutput.write(data)
        if data.last != UInt8(ascii: "\n") {
            FileHandle.standardOutput.write("\n".data(using: .utf8)!)
        }
        try? FileManager.default.removeItem(atPath: outPath)
        // `/usr/bin/open -W` always exits 0 once the bundle terminates via
        // LaunchServices; derive the real exit code from the inner JSON payload.
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            if (obj["ok"] as? Bool) == true {
                exit(0)
            }
            let code = (obj["code"] as? String) ?? "unknown"
            switch code {
            case "enterprise_unsupported":
                exit(5)
            case "cancelled":
                exit(6)
            case "auth_failed":
                exit(7)
            case "ssid_not_found":
                exit(8)
            default:
                exit(2)
            }
        }
        exit(task.terminationStatus != 0 ? task.terminationStatus : 2)
    } else {
        // Inner produced no JSON; never leave the caller with blank
        // stdout — they parse JSON unconditionally. Carry the
        // `open` termination status so the user / log can tell
        // "launchctl rejected the bundle" (non-zero) from "the
        // inner ran but skipped the write path" (zero).
        let status = task.terminationStatus
        let payload = associateJSONError(
            message: "inner produced no output (open exit=\(status))",
            code: "unknown"
        )
        FileHandle.standardOutput.write(payload)
        FileHandle.standardOutput.write("\n".data(using: .utf8)!)
        exit(status != 0 ? status : 2)
    }
}

private func runAssociateInner() -> Never {
    let env = ProcessInfo.processInfo.environment
    guard let ssid = env[AssociateEnv.ssid], !ssid.isEmpty else {
        emitAssociateInnerError(
            message: "missing SSID env",
            code: "unknown",
            exitCode: 2
        )
    }
    let bssidHint = env[AssociateEnv.bssid]

    // Read the piped password if the outer dropped one for us.
    var pipedPassword: String? = nil
    if let pwPath = env[AssociateEnv.pwFile] {
        if var data = try? Data(contentsOf: URL(fileURLWithPath: pwPath)) {
            pipedPassword = String(data: data, encoding: .utf8)
            data.resetBytes(in: 0..<data.count)
        }
        // Defence-in-depth: the outer also tries to remove the file.
        try? FileManager.default.removeItem(atPath: pwPath)
    }

    // `.accessory` so the helper doesn't flash a dock icon when the
    // AppKit sheet path fires. NSAlert.runModal() still brings its
    // window to the front when we `activate(ignoringOtherApps: true)`.
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    let worker = AssociateWorker(
        ssid: ssid,
        bssidHint: bssidHint,
        pipedPassword: pipedPassword
    )
    g_associateWorker = worker
    worker.start()
    app.run()
    exit(0)  // unreachable — worker exits via emitAssociateInnerExit
}

private var g_associateWorker: AssociateWorker?

private final class AssociateWorker: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private let ssid: String
    private let bssidHint: String?
    private var password: String?
    private var done = false

    init(ssid: String, bssidHint: String?, pipedPassword: String?) {
        self.ssid = ssid
        self.bssidHint = bssidHint
        self.password = pipedPassword
    }

    func start() {
        manager.delegate = self
        manager.requestWhenInUseAuthorization()
        manager.startUpdatingLocation()

        // Already-on-this-SSID short-circuit. The user can press `j`
        // on the row of the network they're currently associated to
        // (per the spec scenario "User opens detail on the currently-
        // associated SSID and presses j"); we don't need to scan +
        // re-associate — that would tear the link down for no gain.
        // CWInterface.ssid() is TCC-redacted to nil in unprivileged
        // processes, but inside the LaunchServices-attributed bundle
        // it's populated, so this check fires reliably.
        let client = CWWiFiClient.shared()
        if let iface = client.interface(),
           let live = iface.ssid(),
           live == ssid {
            done = true
            emitAssociateInnerExit(
                payload: associateJSONOK(
                    bssid: iface.bssid(),
                    keychainSaved: false
                ),
                exitCode: 0
            )
        }

        attemptResolve(attempt: 0)
    }

    func locationManager(
        _ manager: CLLocationManager,
        didChangeAuthorization status: CLAuthorizationStatus
    ) { /* no-op; the scan retry loop drives forward progress */ }

    private func attemptResolve(attempt: Int) {
        guard !done else { return }
        // 12 attempts × ~0.5 s + scan call time (~0.1 s cached,
        // ~3 s fresh). Total budget ~6-20 s — wide enough for a
        // cold helper-bundle launch to complete the CoreLocation
        // registration handshake before we give up. The previous
        // budget (6 attempts) timed out on a freshly-spawned
        // bundle with the user clearly seeing the SSID in the TUI.
        if attempt >= 12 {
            done = true
            emitAssociateInnerExit(
                payload: associateJSONError(
                    message: "SSID \(ssid) not in scan range "
                        + "(\(attempt) attempts, no match)",
                    code: "ssid_not_found"
                ),
                exitCode: 8
            )
        }
        let client = CWWiFiClient.shared()
        guard let iface = client.interface() else {
            done = true
            emitAssociateInnerExit(
                payload: associateJSONError(
                    message: "no Wi-Fi interface",
                    code: "unknown"
                ),
                exitCode: 2
            )
        }
        let networks: Set<CWNetwork>
        do {
            networks = try iface.scanForNetworks(withName: nil)
        } catch {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.attemptResolve(attempt: attempt + 1)
            }
            return
        }
        var match: CWNetwork? = nil
        for net in networks where net.ssid == ssid {
            if let hint = bssidHint?.lowercased(),
               let nb = net.bssid?.lowercased(),
               nb == hint {
                match = net
                break
            }
            if match == nil { match = net }
        }
        guard let target = match else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.attemptResolve(attempt: attempt + 1)
            }
            return
        }
        proceed(net: target, iface: iface)
    }

    private func proceed(net: CWNetwork, iface: CWInterface) {
        done = true
        if isEnterpriseOnly(net) {
            emitAssociateInnerExit(
                payload: associateJSONError(
                    message: associateEnterpriseHint(),
                    code: "enterprise_unsupported"
                ),
                exitCode: 5
            )
        }
        // Caller-supplied password path — skip the sheet, the caller
        // told us exactly what to use.
        if let pw = password, !pw.isEmpty {
            do {
                try iface.associate(to: net, password: pw)
                password = nil
                emitAssociateInnerExit(
                    payload: associateJSONOK(bssid: net.bssid, keychainSaved: false),
                    exitCode: 0
                )
            } catch {
                password = nil
                emitAssociateInnerExit(
                    payload: associateJSONError(
                        message: error.localizedDescription,
                        code: "auth_failed"
                    ),
                    exitCode: 7
                )
            }
        }
        // Open network: no Keychain involvement, password is nil.
        if net.supportsSecurity(.none) {
            do {
                try iface.associate(to: net, password: nil)
                emitAssociateInnerExit(
                    payload: associateJSONOK(
                        bssid: net.bssid,
                        keychainSaved: false,
                        keychainRead: "skipped-open"
                    ),
                    exitCode: 0
                )
            } catch {
                emitAssociateInnerExit(
                    payload: associateJSONError(
                        message: error.localizedDescription,
                        code: "auth_failed"
                    ),
                    exitCode: 7
                )
            }
            return
        }
        // Secured network: explicit cached-credential lookup, then
        // sheet on miss. We do NOT try `associate(...password: nil)`
        // here — CoreWLAN's raw primitive doesn't read from Keychain
        // on its own (only WiFiAgent does, and we are not it), so
        // that call would just spin for 3-5 s before throwing.
        let read = attemptKeychainRead(ssid: ssid)
        let keychainReadVariant = read.variant
        if let saved = read.password {
            do {
                try iface.associate(to: net, password: saved)
                emitAssociateInnerExit(
                    payload: associateJSONOK(
                        bssid: net.bssid,
                        keychainSaved: false,
                        keychainRead: keychainReadVariant
                    ),
                    exitCode: 0
                )
            } catch {
                // Stale cached password (AP key rotation, mismatched
                // BSSID, etc). Fall through to the sheet — on
                // resubmit, attemptKeychainWrite hits errSecDuplicateItem
                // and SecItemUpdate rewrites the data in place,
                // preserving the existing .userPresence ACL. The read
                // succeeded (variant == "diting") so we surface that
                // on the eventual emit — debug signal that this was a
                // stale-cache recovery, not a first-time-join.
                DispatchQueue.main.async { [weak self] in
                    self?.showPasswordSheet(
                        net: net,
                        iface: iface,
                        keychainReadVariant: keychainReadVariant
                    )
                }
                return
            }
        }
        // Miss / denied / err — go straight to the sheet. variant
        // is plumbed onto the response if/when the sheet path emits.
        DispatchQueue.main.async { [weak self] in
            self?.showPasswordSheet(
                net: net,
                iface: iface,
                keychainReadVariant: keychainReadVariant
            )
        }
    }

    private func showPasswordSheet(
        net: CWNetwork,
        iface: CWInterface,
        keychainReadVariant: String = "miss"
    ) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.alertStyle = .informational
        alert.messageText = associatePromptTitle(ssid: ssid)
        alert.informativeText = associatePromptBody()

        let pwField = NSSecureTextField(frame: NSRect(x: 0, y: 30, width: 260, height: 24))
        let rememberBtn = NSButton(
            checkboxWithTitle: associateRememberLabel(),
            target: nil,
            action: nil
        )
        rememberBtn.state = .on
        rememberBtn.frame = NSRect(x: 0, y: 0, width: 260, height: 22)
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 260, height: 60))
        container.addSubview(pwField)
        container.addSubview(rememberBtn)
        alert.accessoryView = container

        alert.addButton(withTitle: associateJoinLabel())
        let cancelButton = alert.addButton(withTitle: associateCancelLabel())
        cancelButton.keyEquivalent = "\u{1b}"  // Esc

        alert.window.initialFirstResponder = pwField

        let resp = alert.runModal()
        if resp == .alertFirstButtonReturn {
            let typed = pwField.stringValue
            let rememberOn = (rememberBtn.state == .on)
            do {
                try iface.associate(to: net, password: typed)
                let saved = rememberOn
                    ? attemptKeychainWrite(ssid: ssid, password: typed)
                    : false
                pwField.stringValue = ""
                emitAssociateInnerExit(
                    payload: associateJSONOK(
                        bssid: net.bssid,
                        keychainSaved: saved,
                        keychainRead: keychainReadVariant
                    ),
                    exitCode: 0
                )
            } catch {
                pwField.stringValue = ""
                emitAssociateInnerExit(
                    payload: associateJSONError(
                        message: error.localizedDescription,
                        code: "auth_failed"
                    ),
                    exitCode: 7
                )
            }
        } else {
            emitAssociateInnerExit(
                payload: associateJSONError(
                    message: "user cancelled",
                    code: "cancelled"
                ),
                exitCode: 6
            )
        }
    }
}

private func isEnterpriseOnly(_ net: CWNetwork) -> Bool {
    let enterprise: [CWSecurity] = [.wpaEnterprise, .wpa2Enterprise, .wpa3Enterprise]
    let personal: [CWSecurity] = [.none, .WEP, .wpaPersonal, .wpa2Personal, .wpa3Personal]
    let supportsEnt = enterprise.contains(where: { net.supportsSecurity($0) })
    if !supportsEnt { return false }
    return !personal.contains(where: { net.supportsSecurity($0) })
}

/// Read a saved Wi-Fi password from the user's login keychain
/// via `Security.framework`'s `SecItemCopyMatching`. The entry
/// lives under our own service namespace
/// (`com.chenchaoyi.diting.tianer`) — we deliberately do NOT probe
/// macOS's own `AirPort/<SSID>` items in the System keychain.
/// That path is gated by Authorization Services rule
/// `authenticate-admin-nonshared`, which forces a fresh admin
/// password every read and does not accept biometric substitution
/// (confirmed via macOS Sequoia behaviour observed in PR #75).
///
/// Items we write here carry a `.userPresence` access-control flag
/// (see `attemptKeychainWrite`). macOS resolves that at read time
/// against the user's configured authentication path: Touch ID on
/// capable Macs, Apple Watch unlock if paired, otherwise the login
/// password (NOT admin password — different Authorization right).
///
/// Returns `(password, variant)`:
///   - `variant == "diting"` — cached read succeeded, password is non-nil
///   - `variant == "miss"`   — no entry for this SSID
///   - `variant == "denied"` — user dismissed the Touch ID / login-pw dialog
///   - `variant == "err:N"`  — any other OSStatus, surfaced for debug
///
/// The caller (the associate worker) drops the password into
/// `CWInterface.associate(toNetwork:password:error:)` on hit and
/// falls through to the AppKit sheet on miss / denied / err.
private let kDitingKeychainService = "dev.ccy.diting.desktop"
private let kLegacyDitingKeychainService = "com.chenchaoyi.diting.tianer"

private func attemptKeychainRead(ssid: String) -> (password: String?, variant: String) {
    let prompt = keychainReadPrompt(ssid: ssid)
    let primary = readSecGenericPassword(
        service: kDitingKeychainService,
        account: ssid,
        prompt: prompt
    )
    if primary.variant != "miss" {
        return primary
    }
    return readSecGenericPassword(
        service: kLegacyDitingKeychainService,
        account: ssid,
        prompt: prompt
    )
}

/// Locale-aware reason string for `kSecUseOperationPrompt`. The
/// OS surfaces this in the Touch ID / login-password dialog so the
/// user sees why authentication is being requested. Locale picked
/// from `LANG` / `LC_ALL` so a `--lang zh` diting run shows ZH text
/// here too; note that on some macOS versions the dialog renders
/// against the system locale regardless — Apple does not guarantee
/// `kSecUseOperationPrompt` is honoured. Passing it anyway costs
/// nothing.
private func keychainReadPrompt(ssid: String) -> String {
    let env = ProcessInfo.processInfo.environment
    let lang = (env["DITING_LANG"]
                ?? env["LC_ALL"]
                ?? env["LANG"]
                ?? "").lowercased()
    if lang.hasPrefix("zh") {
        return "diting 想要连接 Wi-Fi “\(ssid)”"
    }
    return "diting wants to join Wi-Fi “\(ssid)”"
}

private func readSecGenericPassword(
    service: String,
    account: String,
    prompt: String
) -> (password: String?, variant: String) {
    let authContext = LAContext()
    authContext.localizedReason = prompt
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: service,
        kSecAttrAccount as String: account,
        kSecReturnData as String: true,
        kSecMatchLimit as String: kSecMatchLimitOne,
        kSecUseAuthenticationContext as String: authContext,
    ]
    var result: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &result)
    switch status {
    case errSecSuccess:
        guard let data = result as? Data,
              let pw = String(data: data, encoding: .utf8),
              !pw.isEmpty else {
            return (nil, "miss")
        }
        return (pw, "diting")
    case errSecItemNotFound:
        return (nil, "miss")
    case errSecUserCanceled:
        return (nil, "denied")
    default:
        return (nil, "err:\(status)")
    }
}

/// Persist a Wi-Fi password to the user's login keychain so the
/// next `j` on the same SSID can recover it silently (gated by a
/// single Touch ID / login-password gesture — see the read path).
///
/// Items are written under our own `kSecAttrService` namespace
/// (`com.chenchaoyi.diting.tianer`); we never write to
/// `kSecAttrService = "AirPort"` (would compete with macOS's own
/// menu-bar-managed entries) and we never set
/// `kSecAttrSynchronizable` (Wi-Fi passwords stay on this Mac, no
/// iCloud Keychain sync).
///
/// Each `SecItemAdd` attaches a `.userPresence` access-control
/// flag, which resolves at read time to Touch ID, Apple Watch
/// unlock, or login passcode depending on hardware + System
/// Settings. We deliberately avoid `.biometryAny` (would lock
/// Macs without a sensor out entirely) and `.biometryCurrentSet`
/// (adding a new fingerprint would invalidate the entry).
///
/// `SecItemAdd` returns `errSecDuplicateItem` when the SSID has
/// been joined through diting before and the cached password
/// changed (AP key rotation; user typed a fresh one in our sheet
/// because the old cached value `auth_failed`'d). In that path we
/// fall back to `SecItemUpdate` writing **only `kSecValueData`**
/// — passing any other attribute would let macOS replace the
/// item's `kSecAttrAccessControl`, which would re-prompt the user
/// for the `.userPresence` ACL on the next read. Keep the update
/// minimal so rotation is silent on the write side.
private func attemptKeychainWrite(ssid: String, password: String) -> Bool {
    guard let pwData = password.data(using: .utf8) else { return false }
    var sacError: Unmanaged<CFError>?
    guard let access = SecAccessControlCreateWithFlags(
        nil,
        kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        .userPresence,
        &sacError
    ) else {
        // ACL construction failed — extremely unlikely (would mean
        // the user's macOS install lacks the Security framework).
        // Per spec: keychain failures SHALL NOT abort the join, just
        // report keychain_saved: false. Don't try to write without
        // an ACL (that would defeat the whole point of the change).
        return false
    }
    let baseAttrs: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: kDitingKeychainService,
        kSecAttrAccount as String: ssid,
    ]
    var addAttrs = baseAttrs
    addAttrs[kSecValueData as String] = pwData
    addAttrs[kSecAttrAccessControl as String] = access
    let addStatus = SecItemAdd(addAttrs as CFDictionary, nil)
    if addStatus == errSecSuccess { return true }
    if addStatus == errSecDuplicateItem {
        // ACL preservation: update attrs MUST contain only
        // kSecValueData. Adding kSecAttrAccessControl here would
        // re-set the ACL and force the user to re-grant
        // .userPresence on the next read.
        let updateStatus = SecItemUpdate(
            baseAttrs as CFDictionary,
            [kSecValueData as String: pwData] as CFDictionary
        )
        return updateStatus == errSecSuccess
    }
    return false
}

private func associateJSONOK(
    bssid: String?,
    keychainSaved: Bool,
    keychainRead: String? = nil
) -> Data {
    var payload: [String: Any] = [
        "schema": 1,
        "ok": true,
        "keychain_saved": keychainSaved,
    ]
    if let b = bssid { payload["bssid"] = b }
    // `keychain_read` is a diagnostic-only field: which path
    // supplied the cached credential — "diting" on hit, "miss" /
    // "denied" / "err:<status>" on the sheet path, "skipped-open"
    // for open networks. Python ignores unknown JSON keys, so
    // this is safe to log even when the TUI doesn't surface it.
    if let kr = keychainRead { payload["keychain_read"] = kr }
    return (try? JSONSerialization.data(
        withJSONObject: payload,
        options: [.sortedKeys]
    )) ?? Data()
}

private func associateJSONError(message: String, code: String) -> Data {
    let payload: [String: Any] = [
        "schema": 1,
        "error": message,
        "code": code,
    ]
    return (try? JSONSerialization.data(
        withJSONObject: payload,
        options: [.sortedKeys]
    )) ?? Data()
}

/// Outer-half error path: always writes to stdout (no OUT file yet)
/// and exits. Python parser reads from stdout.
private func emitAssociateOuterError(
    message: String, code: String, exitCode: Int32
) -> Never {
    let data = associateJSONError(message: message, code: code)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
    exit(exitCode)
}

/// Inner-half exit path: prefers the OUT file so the outer can relay
/// the response unchanged; falls back to stdout when run standalone.
private func emitAssociateInnerExit(payload: Data, exitCode: Int32) -> Never {
    if let outPath = ProcessInfo.processInfo.environment[AssociateEnv.outFile] {
        var data = payload
        if data.last != UInt8(ascii: "\n") {
            data.append(0x0a)
        }
        try? data.write(to: URL(fileURLWithPath: outPath), options: .atomic)
    } else {
        FileHandle.standardOutput.write(payload)
        FileHandle.standardOutput.write("\n".data(using: .utf8)!)
    }
    exit(exitCode)
}

private func emitAssociateInnerError(
    message: String, code: String, exitCode: Int32
) -> Never {
    emitAssociateInnerExit(
        payload: associateJSONError(message: message, code: code),
        exitCode: exitCode
    )
}

// AppKit sheet + Enterprise hint string lookups. Mirrors the
// `detectHelperLang()` switch that the install-time status window
// uses — keeps the helper's user-facing surface speaking one
// language consistently.
private func associateEnterpriseHint() -> String {
    detectHelperLang() == .zh
        ? "企业 / 802.1X 网络请先用系统 Wi-Fi 菜单加入一次，之后 diting 才能使用保存的凭据。"
        : "Enterprise / 802.1X — join from the system Wi-Fi menu first; diting can use the saved credential afterwards."
}

private func associatePromptTitle(ssid: String) -> String {
    detectHelperLang() == .zh
        ? "请输入 \"\(ssid)\" 的密码"
        : "Enter the password for \"\(ssid)\""
}

private func associatePromptBody() -> String {
    detectHelperLang() == .zh ? "Wi-Fi 密码" : "Wi-Fi password"
}

private func associateRememberLabel() -> String {
    detectHelperLang() == .zh ? "记住此网络" : "Remember this network"
}

private func associateJoinLabel() -> String {
    detectHelperLang() == .zh ? "加入" : "Join"
}

private func associateCancelLabel() -> String {
    detectHelperLang() == .zh ? "取消" : "Cancel"
}

