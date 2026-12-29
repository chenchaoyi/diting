// Shared TCC responsibility-disclaim and localization helpers.

import Foundation

// macOS attaches every spawned process a "responsible" pid for TCC
// purposes — typically the GUI ancestor that started the chain (e.g.
// Warp, iTerm2, Terminal). When diting's Python TUI invokes us as
// `<bundle>/Contents/MacOS/diting-tianer ble-scan` from inside such
// a terminal, the responsible process is the terminal app, *not* this
// helper. CoreBluetooth's TCC check then looks up
// NSBluetoothAlwaysUsageDescription in the responsible app's
// Info.plist — which never declares it — and SIGABRTs us with a
// privacy-violation crash.
//
// The fix is to disclaim our inherited responsibility before doing
// any TCC-protected work, so the kernel records *us* as our own
// responsible process. This is done by posix_spawn'ing ourselves once
// with a private spawn-attribute (`responsibility_spawnattrs_setdisclaim`)
// and exiting in the original process. The re-spawned child sees its
// own bundle Info.plist (now embedded into __TEXT,__info_plist as well
// as Contents/Info.plist), TCC accepts the usage description, and the
// scan proceeds normally. The disclaim env-var stops infinite recursion.
//
// CoreLocation's TCC check is more lenient than CoreBluetooth's — it
// resolves usage descriptions via Bundle.main with a fallback path —
// which is why the existing `scan` (Wi-Fi) subcommand works without
// disclaim. Only the BLE path needs this hop.

@_silgen_name("responsibility_spawnattrs_setdisclaim")
private func responsibility_spawnattrs_setdisclaim(
    _ attrs: UnsafeMutablePointer<posix_spawnattr_t?>, _ disclaim: Int32
) -> Int32

let kDisclaimEnv = "DITING_HELPER_DISCLAIMED"

func reExecWithDisclaimedResponsibility() -> Never {
    var attrs: posix_spawnattr_t? = nil
    posix_spawnattr_init(&attrs)
    defer { posix_spawnattr_destroy(&attrs) }
    _ = responsibility_spawnattrs_setdisclaim(&attrs, 1)

    // Block termination signals across posix_spawn so an early SIGTERM cannot
    // kill the wrapper before `g_disclaimChildPid` and forwarding handlers are
    // armed (which would orphan the disclaimed child). Give the child an empty
    // signal mask via POSIX_SPAWN_SETSIGMASK so it starts unblocked.
    let forwarded: [Int32] = [SIGTERM, SIGINT, SIGHUP]
    var blockMask = sigset_t()
    sigemptyset(&blockMask)
    for sig in forwarded { sigaddset(&blockMask, sig) }
    var prevMask = sigset_t()
    sigprocmask(SIG_BLOCK, &blockMask, &prevMask)

    var childMask = sigset_t()
    sigemptyset(&childMask)
    posix_spawnattr_setflags(&attrs, Int16(POSIX_SPAWN_SETSIGMASK))
    posix_spawnattr_setsigmask(&attrs, &childMask)

    // Resolve the actual bundle executable path rather than raw argv[0] so
    // PATH or symlink invocations don't fail with ENOENT in posix_spawn.
    let resolvedExe = Bundle.main.executablePath ?? CommandLine.arguments[0]
    let exePath = strdup(resolvedExe)!
    defer { free(exePath) }

    let argvCopies: [UnsafeMutablePointer<CChar>] = CommandLine.arguments.map { strdup($0)! }
    defer { argvCopies.forEach { free($0) } }
    var argv: [UnsafeMutablePointer<CChar>?] = argvCopies.map { Optional($0) }
    argv.append(nil)

    // Add the disclaim marker to the environment so the child knows
    // it has already been re-spawned and proceeds straight to the
    // scanner instead of looping back here.
    var env = ProcessInfo.processInfo.environment
    env[kDisclaimEnv] = "1"
    let envCopies: [UnsafeMutablePointer<CChar>] = env.map { strdup("\($0.key)=\($0.value)")! }
    defer { envCopies.forEach { free($0) } }
    var envp: [UnsafeMutablePointer<CChar>?] = envCopies.map { Optional($0) }
    envp.append(nil)

    var pid: pid_t = 0
    let rc = argv.withUnsafeMutableBufferPointer { argvBuf in
        envp.withUnsafeMutableBufferPointer { envBuf in
            posix_spawn(&pid, exePath, nil, &attrs,
                        argvBuf.baseAddress, envBuf.baseAddress)
        }
    }
    if rc != 0 {
        sigprocmask(SIG_SETMASK, &prevMask, nil)
        let payload: [String: Any] = ["error": "disclaim spawn failed: errno \(rc)"]
        if let data = try? JSONSerialization.data(withJSONObject: payload) {
            FileHandle.standardError.write(data)
            FileHandle.standardError.write("\n".data(using: .utf8)!)
        }
        exit(1)
    }

    // Arm child PID and signal forwarders BEFORE unblocking termination signals.
    g_disclaimChildPid = pid
    for sig in forwarded {
        signal(sig) { s in
            if g_disclaimChildPid > 0 {
                kill(g_disclaimChildPid, s)
            }
        }
    }
    sigprocmask(SIG_SETMASK, &prevMask, nil)

    var status: Int32 = 0
    var wr: pid_t = 0
    repeat {
        wr = waitpid(pid, &status, 0)
    } while wr == -1 && errno == EINTR
    if wr < 0 {
        exit(1)
    }
    let exitCode: Int32
    if (status & 0x7f) == 0 {
        exitCode = (status >> 8) & 0xff
    } else {
        exitCode = 128 + (status & 0x7f)  // signaled
    }
    exit(exitCode)
}

private var g_disclaimChildPid: pid_t = 0

// ---------------------------------------------------------------------
// App-mode localization
//
// Resolution order matches the Python CLI's i18n: DITING_LANG env var
// first (so `open --env DITING_LANG=zh bundle.app` from the Python
// launcher wins), then the user's macOS locale preference. install.sh's
// first-launch `open -g` can't pass env, so the macOS preference is the
// fallback that gets the first popup right for a Chinese-locale user.
// ---------------------------------------------------------------------

enum HelperLang { case en, zh }

func detectHelperLang() -> HelperLang {
    if let raw = ProcessInfo.processInfo.environment["DITING_LANG"]?
        .trimmingCharacters(in: .whitespacesAndNewlines),
       !raw.isEmpty {
        return raw.lowercased().hasPrefix("zh") ? .zh : .en
    }
    // Fall back to the same source macOS uses to pick the bundle's
    // .lproj for TCC prompts (Bundle.preferredLocalizations) rather
    // than the user-global Locale.preferredLanguages. Under
    // LaunchServices these two can return different first entries —
    // the helper used to render its status window in English while
    // macOS's Location prompt rendered "谛听 · 天耳" in the same
    // session. Using Bundle.preferredLocalizations guarantees that
    // the helper UI and the macOS prompts speak the same language.
    if let pref = Bundle.main.preferredLocalizations.first?.lowercased(),
       pref.hasPrefix("zh") {
        return .zh
    }
    return .en
}

struct HelperStrings {
    let lang: HelperLang
    var title: String        { lang == .zh ? "diting 天耳" : "diting tianer" }
    var intro: String {
        switch lang {
        case .zh:
            return "这个辅助 .app 让 diting（Python TUI）能够读取附近 Wi-Fi 的 SSID / BSSID，并扫描附近 BLE 设备 —— 否则 macOS 的「定位服务」和「蓝牙」权限会拦下 Python 进程。下面的弹窗点 Allow 各一次（只用一次），授权完毕关闭此窗口即可。"
        case .en:
            return "This helper exists so diting (the Python TUI) can read nearby Wi-Fi network names / BSSIDs and scan for nearby BLE devices without being blocked by macOS Location Services or Bluetooth permissions. Grant the prompts below — a one-time action — and you can close this window."
        }
    }
    var requestingStatus: String { lang == .zh ? "正在请求权限…" : "Requesting permissions..." }
    var allGranted: String {
        switch lang {
        case .zh:
            return "全部权限已授予。本窗口将在几秒后自动关闭…"
        case .en:
            return "All permissions granted. This window will close automatically in a few seconds..."
        }
    }
    // Neutral closer for the case where the flow finished but not every
    // grant was allowed — `allGranted` would mislead.
    var closingWindow: String {
        switch lang {
        case .zh:
            return "本窗口将在几秒后自动关闭…"
        case .en:
            return "This window will close automatically in a few seconds..."
        }
    }
    // Location lines
    func locationWaiting() -> String { lang == .zh ? "定位服务：等待用户决定…" : "Location: waiting for permission decision..." }
    func locationRestricted() -> String { lang == .zh ? "定位服务：被系统策略限制。" : "Location: restricted by a system policy." }
    func locationDenied() -> String {
        lang == .zh
            ? "定位服务：被拒绝。请到 系统设置 → 隐私与安全性 → 定位服务 → diting-tianer 启用。"
            : "Location: denied. Enable it in System Settings → Privacy & Security → Location Services → diting-tianer."
    }
    func locationGranted() -> String { lang == .zh ? "定位服务：已授权。" : "Location: granted." }
    func locationUnknown(_ raw: Int) -> String { lang == .zh ? "定位服务：未知状态 \(raw)。" : "Location: unknown state \(raw)." }
    // Bluetooth lines
    func bluetoothQuerying() -> String { lang == .zh ? "蓝牙：正在查询状态…" : "Bluetooth: querying state..." }
    func bluetoothResetting() -> String { lang == .zh ? "蓝牙：正在重置…" : "Bluetooth: resetting..." }
    func bluetoothUnsupported() -> String { lang == .zh ? "蓝牙：本机硬件不支持。" : "Bluetooth: unsupported on this hardware." }
    func bluetoothUnauthorized() -> String {
        lang == .zh
            ? "蓝牙：被拒绝。请到 系统设置 → 隐私与安全性 → 蓝牙 → diting-tianer 启用。"
            : "Bluetooth: denied. Enable it in System Settings → Privacy & Security → Bluetooth → diting-tianer."
    }
    func bluetoothOff() -> String { lang == .zh ? "蓝牙：已关闭。请在控制中心打开蓝牙。" : "Bluetooth: turned off. Toggle it on in Control Center." }
    func bluetoothGranted() -> String { lang == .zh ? "蓝牙：已授权。" : "Bluetooth: granted." }
    func bluetoothUnknown(_ raw: Int) -> String { lang == .zh ? "蓝牙：未知状态 \(raw)。" : "Bluetooth: unknown state \(raw)." }
    // Notification lines
    func notificationsPending() -> String { lang == .zh ? "通知：等待用户决定…" : "Notifications: waiting for permission decision..." }
    func notificationsGranted() -> String { lang == .zh ? "通知：已授权。" : "Notifications: granted." }
    func notificationsDenied() -> String {
        lang == .zh
            ? "通知：被拒绝。可到 系统设置 → 通知 → diting · 天耳 重新开启。"
            : "Notifications: denied. Re-enable in System Settings → Notifications → diting · tianer."
    }
    // Step markers
    var pendingMarker: String   { "→ " }
    var inactiveMarker: String  { "  " }
    func stepPrefix(_ n: Int, of total: Int) -> String { "\(n)/\(total) " }
}

