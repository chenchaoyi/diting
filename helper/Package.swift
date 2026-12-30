// swift-tools-version:5.9
import PackageDescription

// `Info.plist` is embedded into the binary's `__TEXT,__info_plist` section
// in addition to being copied to `diting.app/Contents/Info.plist`
// during build. The bundle copy is what Finder / launchd / Gatekeeper read
// for GUI launches; the embedded copy is what TCC reads when the binary is
// spawned directly as a subprocess (the path our Python TUI uses for both
// `scan` and `ble-scan`). Without the embed, TCC sends SIGABRT on the
// first CBCentralManager call from a subprocess invocation, claiming
// `NSBluetoothAlwaysUsageDescription` is missing — even though the bundle
// plist has it — because the strict TCC path does not fall back to
// Contents/Info.plist when bundle context was not set up by launchd.
//
// Like `gtmux/macapp/Package.swift`, core Menu Bar & helper logic lives in
// library target `DitingAppCore` so `DitingMenuBarTests` can exercise real
// SwiftUI views, AppKit layout/truncation invariants, kqueue watchers, and
// mock-CLI controller flows via `swift test`.
let package = Package(
    name: "diting-app",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "diting-app", targets: ["diting-app"]),
    ],
    targets: [
        .target(
            name: "DitingAppCore",
            path: "Sources/diting-tianer"
        ),
        .executableTarget(
            name: "diting-app",
            dependencies: ["DitingAppCore"],
            path: "Sources/DitingAppLauncher",
            linkerSettings: [
                .unsafeFlags([
                    "-Xlinker", "-sectcreate",
                    "-Xlinker", "__TEXT",
                    "-Xlinker", "__info_plist",
                    "-Xlinker", "Info.plist",
                ])
            ]
        ),
        .testTarget(
            name: "DitingMenuBarTests",
            dependencies: ["DitingAppCore"],
            path: "Tests/DitingMenuBarTests"
        ),
    ]
)
