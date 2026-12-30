// AppKit onboarding window (`open diting-tianer.app`).

import Cocoa
import CoreBluetooth
import CoreLocation
import Foundation
import UserNotifications

// ---------------------------------------------------------------------
// App mode (Finder launch / open)
// ---------------------------------------------------------------------

private enum InstallStep: Int {
    case requestingLocation = 1
    case requestingBluetooth
    case requestingNotifications
    case allDone
}

// Per-row visual state for the status window. Drives the leading glyph's
// SF Symbol and color.
private enum RowStatus { case pending, current, granted, denied }

// A single status row in the window: a leading glyph + a text label.
private struct PermRow {
    let container: NSStackView
    let icon: NSImageView
    let label: NSTextField
}

// diting brand orange (rgb 254,166,43) — the one warm accent, used for the
// in-progress step glyph so the window reads as the same instrument as the TUI.
private let kBrandOrange = NSColor(srgbRed: 254.0 / 255.0,
                                   green: 166.0 / 255.0,
                                   blue: 43.0 / 255.0, alpha: 1.0)

final class HelperAppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, CLLocationManagerDelegate, CBCentralManagerDelegate {
    var terminateOnComplete: Bool = true
    var onWindowClosed: (() -> Void)?
    private var window: NSWindow?
    private var rows: [PermRow] = []
    private var footnote: NSTextField!
    private var locationManager = CLLocationManager()
    private var bluetoothManager: CBCentralManager?
    private var locationSettled = false
    private var bluetoothSettled = false
    private var notificationsSettled = false
    private var notificationsGranted = false
    private var autoCloseScheduled = false
    private var windowGeneration: UInt64 = 0
    private var step: InstallStep = .requestingLocation
    private var strings = HelperStrings(lang: detectHelperLang())

    var hasVisibleWindow: Bool {
        window?.isVisible == true
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        presentOnboardingWindow()
    }

    func presentOnboardingWindow() {
        strings = HelperStrings(lang: detectHelperLang())
        NSApp.setActivationPolicy(.regular)
        if let existing = window {
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        windowGeneration &+= 1
        rows = []
        locationSettled = false
        bluetoothSettled = false
        notificationsSettled = false
        notificationsGranted = false
        autoCloseScheduled = false
        step = .requestingLocation
        locationManager.delegate = nil
        locationManager = CLLocationManager()
        bluetoothManager?.delegate = nil
        bluetoothManager = nil
        let pad: CGFloat = 24
        let contentWidth: CGFloat = 480
        let textWidth = contentWidth - pad * 2

        let body = NSStackView()
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 14
        body.translatesAutoresizingMaskIntoConstraints = false

        // App icon (the diting logo, from the bundle's AppIcon.icns).
        let iconView = NSImageView()
        iconView.image = NSApp.applicationIconImage
        iconView.imageScaling = .scaleProportionallyUpOrDown
        iconView.translatesAutoresizingMaskIntoConstraints = false
        iconView.widthAnchor.constraint(equalToConstant: 56).isActive = true
        iconView.heightAnchor.constraint(equalToConstant: 56).isActive = true
        body.addArrangedSubview(iconView)

        let title = NSTextField(labelWithString: strings.title)
        title.font = NSFont.systemFont(ofSize: 17, weight: .semibold)
        body.addArrangedSubview(title)

        let intro = NSTextField(wrappingLabelWithString: strings.intro)
        intro.font = NSFont.systemFont(ofSize: 12)
        intro.textColor = .secondaryLabelColor
        intro.preferredMaxLayoutWidth = textWidth
        body.addArrangedSubview(intro)

        // One status row per permission. A small color-coded leading glyph
        // carries the state; the label carries the detail text. Built once;
        // `report()` mutates the glyph + text in place.
        let rowsStack = NSStackView()
        rowsStack.orientation = .vertical
        rowsStack.alignment = .leading
        rowsStack.spacing = 10
        rowsStack.translatesAutoresizingMaskIntoConstraints = false
        for _ in 0..<3 {
            let row = makeRow(textWidth: textWidth - 23)
            rows.append(row)
            rowsStack.addArrangedSubview(row.container)
        }
        body.addArrangedSubview(rowsStack)

        footnote = NSTextField(wrappingLabelWithString: "")
        footnote.font = NSFont.systemFont(ofSize: 12)
        footnote.textColor = .secondaryLabelColor
        footnote.preferredMaxLayoutWidth = textWidth
        footnote.isHidden = true
        body.addArrangedSubview(footnote)

        // Pin the content to the TOP of the container with even padding, so
        // the text never floats in the bottom-left corner under an empty void
        // (the previous layout set translatesAutoresizingMaskIntoConstraints
        // = false but added no constraints, leaving the stack at the origin).
        let container = NSView()
        container.addSubview(body)
        NSLayoutConstraint.activate([
            body.topAnchor.constraint(equalTo: container.topAnchor, constant: pad),
            body.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: pad),
            body.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -pad),
            body.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -pad),
        ])

        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: contentWidth, height: 200),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered,
            defer: false
        )
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.title = strings.title
        win.contentView = container
        window = win
        // Populate rows BEFORE initial layout so fittingSize reflects real text.
        report()
        container.layoutSubtreeIfNeeded()
        let fit = body.fittingSize
        win.setContentSize(NSSize(width: contentWidth, height: fit.height + pad * 2))
        win.center()
        win.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        // Step 1/3 — Location only. The Bluetooth and Notifications
        // requests fire from their predecessor's auth callback, so
        // macOS shows at most one TCC prompt on screen at a time
        // and the status rows update each line in sequence.
        locationManager.delegate = self
        if CLLocationManager.locationServicesEnabled() {
            locationManager.requestWhenInUseAuthorization()
            locationManager.startUpdatingLocation()
            let initialStatus = locationManager.authorizationStatus
            if initialStatus != .notDetermined {
                DispatchQueue.main.async { [weak self] in
                    self?.handleLocationCallback(initialStatus)
                }
            }
        } else {
            // Globally disabled Location Services never fires a settled
            // callback; advance to Bluetooth/Notifications so setup can finish.
            handleLocationCallback(.denied)
        }
        report()
    }

    /// Build one status row: a fixed-size glyph image view next to a wrapping
    /// text label. `report()` later sets the glyph symbol/color and the text.
    private func makeRow(textWidth: CGFloat) -> PermRow {
        let icon = NSImageView()
        icon.translatesAutoresizingMaskIntoConstraints = false
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.widthAnchor.constraint(equalToConstant: 15).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 15).isActive = true
        icon.setContentHuggingPriority(.required, for: .horizontal)

        let label = NSTextField(wrappingLabelWithString: "")
        label.font = NSFont.systemFont(ofSize: 13)
        label.preferredMaxLayoutWidth = textWidth

        let h = NSStackView(views: [icon, label])
        h.orientation = .horizontal
        h.alignment = .top
        h.spacing = 8
        h.translatesAutoresizingMaskIntoConstraints = false
        return PermRow(container: h, icon: icon, label: label)
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        DispatchQueue.main.async { self.handleLocationCallback(status) }
    }

    func locationManager(_ manager: CLLocationManager, didChangeAuthorization status: CLAuthorizationStatus) {
        DispatchQueue.main.async { self.handleLocationCallback(status) }
    }

    private func handleLocationCallback(_ status: CLAuthorizationStatus) {
        if status == .notDetermined {
            // First fire is .notDetermined right after the request;
            // wait for the user's actual choice before advancing.
            report()
            return
        }
        if !locationSettled {
            locationSettled = true
            locationManager.stopUpdatingLocation()
            // Step 2/3 — Bluetooth. Initialising CBCentralManager
            // from a bundle triggers the macOS Bluetooth TCC prompt
            // the first time. The previous prompt is gone, so the
            // user sees this one cleanly on top of the status panel.
            step = .requestingBluetooth
            bluetoothManager = CBCentralManager(delegate: self, queue: nil)
        }
        report()
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        DispatchQueue.main.async { self.handleBluetoothCallback(central.state) }
    }

    private func handleBluetoothCallback(_ state: CBManagerState) {
        switch state {
        case .unknown, .resetting:
            // Still settling. Don't advance yet.
            report()
            return
        default:
            break
        }
        if !bluetoothSettled {
            bluetoothSettled = true
            // Step 3/3 — Notifications. UNUserNotificationCenter's
            // request fires a system prompt on first call. The
            // completion handler is invoked off the main thread,
            // so we re-enter the state machine on the main queue.
            step = .requestingNotifications
            UNUserNotificationCenter.current().requestAuthorization(
                options: [.alert, .sound]
            ) { granted, _ in
                DispatchQueue.main.async {
                    self.handleNotificationsCallback(granted: granted)
                }
            }
        }
        report()
    }

    private func handleNotificationsCallback(granted: Bool) {
        notificationsSettled = true
        notificationsGranted = granted
        step = .allDone
        report()
    }

    private func report() {
        var locStatus = locationManager.authorizationStatus
        if !CLLocationManager.locationServicesEnabled() && locStatus == .notDetermined {
            locStatus = .denied
        }
        let btState = bluetoothManager?.state ?? .unknown

        apply(row: 0,
              text: strings.stepPrefix(1, of: 3) + locationLine(locStatus),
              status: locationRowStatus(locStatus))

        // Show "waiting" if we haven't yet entered this step; otherwise the
        // live BT state line.
        let btText = step.rawValue >= InstallStep.requestingBluetooth.rawValue
            ? bluetoothLine(btState)
            : strings.bluetoothQuerying()
        apply(row: 1,
              text: strings.stepPrefix(2, of: 3) + btText,
              status: bluetoothRowStatus(btState))

        apply(row: 2,
              text: strings.stepPrefix(3, of: 3) + notificationsLine(),
              status: notificationsRowStatus())

        if step == .allDone && !autoCloseScheduled {
            autoCloseScheduled = true
            let requiredGranted = isLocationGranted(locStatus) && btState == .poweredOn
            footnote.stringValue = requiredGranted ? strings.allGranted : strings.closingWindow
            footnote.isHidden = false
            // Refit window height now that the footnote is visible.
            if let win = window, let content = win.contentView {
                content.layoutSubtreeIfNeeded()
                let needed = content.fittingSize.height
                if needed > content.frame.height {
                    win.setContentSize(NSSize(width: content.frame.width, height: needed))
                }
            }
            // 4 s gives the user a beat to actually read the final
            // outcome before the window vanishes. TCC grants are
            // persistent — diting's Python launcher will pick them
            // up on its next poll cycle regardless.
            let scheduledGeneration = windowGeneration
            DispatchQueue.main.asyncAfter(deadline: .now() + 4.0) { [weak self] in
                guard let self = self, self.windowGeneration == scheduledGeneration else { return }
                if self.terminateOnComplete {
                    NSApp.terminate(nil)
                } else {
                    self.window?.close()
                }
            }
        }
    }

    func windowWillClose(_ notification: Notification) {
        windowGeneration &+= 1
        locationManager.stopUpdatingLocation()
        locationManager.delegate = nil
        bluetoothManager?.delegate = nil
        bluetoothManager = nil
        window = nil
        if !terminateOnComplete {
            NSApp.setActivationPolicy(.accessory)
        }
        onWindowClosed?()
    }

    /// Set a row's glyph (symbol + tint) and text for the given status.
    private func apply(row idx: Int, text: String, status: RowStatus) {
        guard idx < rows.count else { return }
        let row = rows[idx]
        row.label.stringValue = text
        let symbol: String
        let color: NSColor
        switch status {
        case .pending:
            symbol = "circle"; color = .tertiaryLabelColor
        case .current:
            symbol = "arrow.right.circle.fill"; color = kBrandOrange
        case .granted:
            symbol = "checkmark.circle.fill"; color = .systemGreen
        case .denied:
            symbol = "exclamationmark.triangle.fill"; color = .systemOrange
        }
        row.icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
        row.icon.contentTintColor = color
        row.label.textColor = (status == .pending) ? .secondaryLabelColor : .labelColor
    }

    private func isLocationGranted(_ s: CLAuthorizationStatus) -> Bool {
        // `.authorizedWhenInUse` is only usable in a case pattern on macOS
        // (it is marked unavailable for `==` comparisons), so switch on it.
        switch s {
        case .authorizedAlways, .authorizedWhenInUse: return true
        default: return false
        }
    }

    private func locationRowStatus(_ s: CLAuthorizationStatus) -> RowStatus {
        switch s {
        case .authorizedAlways, .authorizedWhenInUse:
            return .granted
        case .denied, .restricted:
            return .denied
        default:
            return step == .requestingLocation ? .current : .pending
        }
    }

    private func bluetoothRowStatus(_ s: CBManagerState) -> RowStatus {
        if step.rawValue < InstallStep.requestingBluetooth.rawValue { return .pending }
        switch s {
        case .poweredOn:
            return .granted
        case .unauthorized, .unsupported, .poweredOff:
            return .denied
        default:
            return .current
        }
    }

    private func notificationsRowStatus() -> RowStatus {
        if !notificationsSettled {
            return step == .requestingNotifications ? .current : .pending
        }
        return notificationsGranted ? .granted : .denied
    }

    private func locationLine(_ status: CLAuthorizationStatus) -> String {
        switch status {
        case .notDetermined:
            return strings.locationWaiting()
        case .restricted:
            return strings.locationRestricted()
        case .denied:
            return strings.locationDenied()
        case .authorizedAlways, .authorizedWhenInUse:
            return strings.locationGranted()
        @unknown default:
            return strings.locationUnknown(Int(status.rawValue))
        }
    }

    private func bluetoothLine(_ state: CBManagerState) -> String {
        switch state {
        case .unknown:
            return strings.bluetoothQuerying()
        case .resetting:
            return strings.bluetoothResetting()
        case .unsupported:
            return strings.bluetoothUnsupported()
        case .unauthorized:
            return strings.bluetoothUnauthorized()
        case .poweredOff:
            return strings.bluetoothOff()
        case .poweredOn:
            return strings.bluetoothGranted()
        @unknown default:
            return strings.bluetoothUnknown(Int(state.rawValue))
        }
    }

    private func notificationsLine() -> String {
        if !notificationsSettled {
            return strings.notificationsPending()
        }
        return notificationsGranted
            ? strings.notificationsGranted()
            : strings.notificationsDenied()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        terminateOnComplete
    }
}

