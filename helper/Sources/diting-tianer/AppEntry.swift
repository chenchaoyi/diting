// diting-app — unified macOS Menu Bar app, TCC permission onboarding
// window, and headless CoreWLAN / CoreBluetooth / AVFoundation sidecar.
//
// Roles in one binary (`diting.app/Contents/MacOS/diting-app`):
//
//   diting-app [--menubar]   (launched as `diting.app` from Finder / `open`)
//                              -> runs single-instance `NSStatusItem` Menu Bar
//                                 reading `~/.diting/daemon-status.json`; auto-
//                                 presents the TCC onboarding window on first
//                                 run when Location or Bluetooth is
//                                 `.notDetermined`.
//
//   diting-app --setup       (invoked by `diting setup` / `install.sh`)
//                              -> starts the Menu Bar (or signals the already-
//                                 running Menu Bar via DistributedNotification)
//                                 and opens the TCC permission onboarding
//                                 window in the foreground.
//
//   diting-app scan          (invoked by Python CLI / TUI / daemon)
//                              -> performs a CoreWLAN scan, prints JSON, exits.
//
//   diting-app ble-scan      (invoked by Python BLEPoller)
//                              -> streams CoreBluetooth JSONL ads until SIGTERM.

import Cocoa
import Foundation

let knownSubcommands: Set<String> = [
    "scan", "connection", "ble-scan", "bluetooth-status", "location-status",
    "bluetooth-authorization", "notification-status", "notify",
    "associate", "camsnap", "camstream", "--help", "-h",
]

func stripLaunchServicesProcessSerialArgs(_ args: [String]) -> [String] {
    Array(args.dropFirst().drop(while: { $0.hasPrefix("-psn_") }))
}

func isKnownCocoaGUIFlag(_ arg: String) -> Bool {
    arg == "-AppleLanguages"
        || arg == "--setup"
        || arg == "--menubar"
        || arg.hasPrefix("-psn_")
        || arg.hasPrefix("-NS")
        || arg.hasPrefix("-Apple")
}

/// Validate that all non-subcommand CLI tokens belong to known GUI / Cocoa
/// launch flags (`--setup`, `--menubar`, `-AppleLanguages <tag>`, `-NS*`,
/// `-psn_*`). Returns the first unknown token if any.
func firstUnknownGUIArg(_ tokens: [String]) -> String? {
    var i = 0
    while i < tokens.count {
        let tok = tokens[i]
        if tok == "-AppleLanguages" {
            i += (i + 1 < tokens.count) ? 2 : 1
            continue
        }
        if tok.hasPrefix("-NS") || tok.hasPrefix("-Apple") {
            if i + 1 < tokens.count && !tokens[i + 1].hasPrefix("-") {
                i += 2
            } else {
                i += 1
            }
            continue
        }
        if isKnownCocoaGUIFlag(tok) {
            i += 1
            continue
        }
        return tok
    }
    return nil
}

public func runDitingAppMain() -> Never {
    let args = CommandLine.arguments
    // Skip leading LaunchServices process-serial-number arguments (`-psn_*`)
    // before inspecting for a subcommand.
    let cliArgs = stripLaunchServicesProcessSerialArgs(args)

    if let first = cliArgs.first, knownSubcommands.contains(first) {
        let subArgs = Array(cliArgs.dropFirst())
        switch first {
        case "scan":
            runScanAndDumpJSON()
        case "connection":
            runConnectionAndDumpJSON()
        case "ble-scan":
            runBLEScan()
        case "bluetooth-status":
            runBluetoothStatusProbe()
        case "location-status":
            runLocationStatusProbe()
        case "bluetooth-authorization":
            runBluetoothAuthorizationProbe()
        case "notification-status":
            runNotificationStatusProbe()
        case "notify":
            runNotifyAndExit(args: subArgs)
        case "associate":
            runAssociateAndExit(args: subArgs)
        case "camsnap":
            runCamSnapAndExit(args: subArgs)
        case "camstream":
            runCamStreamAndExit(args: subArgs)
        case "--help", "-h":
            print("""
            diting-app

              (no args) / --menubar
                                Launch the diting Menu Bar app (single-instance
                                NSStatusItem); auto-opens TCC permission setup on
                                first run when Location or Bluetooth is unset.
              --setup           Open the TCC permission onboarding window (Location,
                                Bluetooth, Notifications) and keep the Menu Bar
                                active.
              scan              Perform a CoreWLAN scan and print one JSON
                                document to stdout, then exit. Used by the
                                Python backend as a subprocess.
              connection        Read the current CoreWLAN association identity
                                (SSID, BSSID, channel, country) without running
                                a full network scan, print JSON, and exit.
              ble-scan          Scan nearby BLE advertisements via
                                CoreBluetooth and stream JSON Lines (one ad
                                per line) to stdout until SIGTERM / parent
                                pipe close. Used by the Python BLEPoller.
              bluetooth-status  Probe Bluetooth TCC state and exit non-zero
                                when not granted. No JSON output. Exit codes:
                                0 .poweredOn (granted), 2 timeout / unknown,
                                3 .unauthorized, 4 .poweredOff,
                                5 .unsupported.
              notification-status
                                Probe Notifications TCC state and exit
                                non-zero when not granted. No JSON output.
                                Exit codes: 0 authorized/provisional,
                                2 timeout / unknown, 3 denied,
                                4 notDetermined.
              location-status   Read-only Location TCC probe (no prompt, no
                                scan). Exit 0 authorized, 3 denied,
                                4 notDetermined, 5 restricted.
              bluetooth-authorization
                                Read-only Bluetooth TCC probe (no prompt, no
                                radio). Exit 0 allowedAlways, 3 denied,
                                4 notDetermined, 5 restricted.
              notify --title T --body B [--subtitle S] [--id ID] [--user-info JSON]
                                Post a UserNotification with the bundle's
                                identity (icon = diting logo) and drawer routing.
              associate --ssid S [--bssid B]
                                Associate to SSID S via CoreWLAN (password on
                                STDIN or Keychain / AppKit sheet).
              camsnap [--width W --height H --quality Q]
                                Grab one still frame from the default camera and
                                print {"schema","fmt":"jpeg","w","h","b64"}.
              camstream [--interval S --width W --height H --quality Q]
                                Keep the camera open and stream JSON-Line frames
                                until the parent closes the pipe.
            """)
            exit(0)
        default:
            break
        }
    } else if let bad = firstUnknownGUIArg(cliArgs) {
        FileHandle.standardError.write("unknown subcommand \(bad)\n".data(using: .utf8)!)
        exit(64)
    }

    // GUI mode: single-instance Menu Bar (`NSStatusItem`) + on-demand TCC setup.
    let forceSetup = cliArgs.contains("--setup")
    guard let lockFD = acquireMenuBarSingleInstanceLock() else {
        if forceSetup {
            DistributedNotificationCenter.default().postNotificationName(
                kOpenSetupNotification,
                object: nil,
                userInfo: nil,
                deliverImmediately: true
            )
        }
        exit(0)
    }

    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let delegate = DesktopAppDelegate(forceSetup: forceSetup, lockFD: lockFD)
    app.delegate = delegate
    app.run()
    exit(0)
}
