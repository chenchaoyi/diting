// diting-tianer — Swift sidecar that owns the macOS Location Services
// and Bluetooth permissions so the Python TUI can read unredacted scan-list
// SSIDs / BSSIDs and stream nearby BLE advertisements.
//
// Three roles in one binary:
//
//   diting-tianer           (no args, launched as a .app from Finder
//                               via `open` or by Launch Services)
//                              -> opens a small AppKit window, requests
//                                 Location Services AND Bluetooth
//                                 authorization, parks until the user
//                                 closes the window so the bundle stays
//                                 foregrounded long enough for the
//                                 system prompts.
//
//   diting-tianer scan      (invoked by the Python backend as a
//                               subprocess)
//                              -> performs a CoreWLAN scan, prints a
//                                 single JSON document {"networks": [...]}
//                                 to stdout, exits.
//
//   diting-tianer ble-scan  (invoked by the Python backend as a
//                               long-running subprocess)
//                              -> initialises CBCentralManager and
//                                 streams JSON Lines (one ad per line)
//                                 to stdout until SIGTERM / pipe close.
//
// The bundle's Info.plist declares NSLocationUsageDescription and
// NSBluetoothAlwaysUsageDescription, so the .app shows up in System
// Settings -> Privacy & Security -> Location Services AND Bluetooth
// after first launch and is grantable for both. Once granted, the CLI
// subprocesses inherit the bundle's TCC identity and CoreWLAN /
// CoreBluetooth return full data.


import Cocoa
import Foundation

// ---------------------------------------------------------------------
// Entry
// ---------------------------------------------------------------------

let args = CommandLine.arguments

// Only these tokens are subcommands. Anything else after the binary path
// — most importantly a Cocoa / LaunchServices flag like `-AppleLanguages
// (en)` that `open --args` injects — is NOT a subcommand and MUST fall
// through to the GUI, so `diting setup` / the installer (which open the
// bundle with `--args -AppleLanguages (tag)` to localise the prompts)
// still launch the permission window. Previously the `default` case
// exit(64)'d on `-AppleLanguages`, so the GUI never ran and no prompt
// ever appeared.
let knownSubcommands: Set<String> = [
    "scan", "connection", "ble-scan", "bluetooth-status", "location-status",
    "bluetooth-authorization", "notification-status", "notify",
    "associate", "camsnap", "camstream", "--help", "-h",
]

if args.count > 1, knownSubcommands.contains(args[1]) {
    switch args[1] {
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
        runNotifyAndExit(args: Array(args.dropFirst(2)))
    case "associate":
        runAssociateAndExit(args: Array(args.dropFirst(2)))
    case "camsnap":
        runCamSnapAndExit(args: Array(args.dropFirst(2)))
    case "camstream":
        runCamStreamAndExit(args: Array(args.dropFirst(2)))
    case "--help", "-h":
        print("""
        diting-tianer

          (no args)         Launch the bundle UI; request Location Services
                            and Bluetooth, keep the window open so the
                            system prompts can show.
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
          notify --title T --body B
                            Post a UserNotification with the helper's
                            bundle identity (icon = diting logo).
                            Best-effort; exits within ~1 s regardless
                            of whether macOS surfaced the notification.
                            Used by the Python TUI watchdog.
          associate --ssid S [--bssid B]
                            Associate to SSID S via CoreWLAN. The password
                            is read from STDIN (never argv — `ps` would
                            otherwise see it); empty stdin drives the
                            Keychain-or-AppKit-sheet resolution chain.
                            Writes one JSON object to stdout on every
                            outcome. Exit codes: 0 ok, 5
                            enterprise_unsupported, 6 cancelled, 7
                            auth_failed, 8 ssid_not_found, 64 bad args.
          camsnap [--width W --height H --quality Q]
                            Grab one still frame from the default camera and
                            print {"schema","fmt":"jpeg","w","h","b64"} to
                            stdout. Requests camera access on first run.
                            Exit codes: 0 ok, 2 timeout / no device,
                            3 denied, 5 restricted. Used by the companion
                            remote-camera session.
          camstream [--interval S --width W --height H --quality Q]
                            Keep the camera open and stream JSON-Line frames
                            (one still per line, throttled to --interval,
                            default ~4 fps) until the parent closes the pipe.
                            Warms up once, so the preview is smooth. Same
                            camera-auth exit codes as camsnap.
        """)
        exit(0)
    default:
        break  // unreachable — guarded by knownSubcommands above
    }
} else if args.count > 1, !args[1].hasPrefix("-") {
    // A non-flag token that is not a known subcommand → a genuine typo.
    // (Flags fall through to the GUI; see the knownSubcommands note.)
    FileHandle.standardError.write("unknown subcommand \(args[1])\n".data(using: .utf8)!)
    exit(64)
}

// No subcommand, or a Cocoa / LaunchServices flag (e.g. `-AppleLanguages`):
// launch the GUI permission window so the macOS prompts can show.
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = HelperAppDelegate()
app.delegate = delegate
app.run()
