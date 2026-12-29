// CoreBluetooth + IOBluetooth scan subcommand (`diting-tianer ble-scan`).
// Emits raw Schema-4 advertisement fields only; canonical protocol
// classification lives in Python (`diting.ble.detect_advertisement`).

import CoreBluetooth
import Foundation
// IOBluetooth is needed for the connected-peripherals enumeration.
// CoreBluetooth's retrieveConnectedPeripherals(withServices:) only
// returns peripherals connected via a CBCentralManager.connect()
// call from some user-space app — it does NOT see system-level
// connections (Magic Keyboard / Mouse via HID, AirPods via A2DP,
// etc.) which are managed entirely outside CoreBluetooth. Those
// surface only through IOBluetooth's pairedDevices() roster, the
// same path System Settings and `system_profiler SPBluetoothDataType`
// take. IOBluetooth is "soft-deprecated" but fully functional on
// macOS 26 and remains the only public API for this query.
import IOBluetooth

/// 16-bit Bluetooth SIG service UUIDs we ask CoreBluetooth to enumerate
/// when listing currently-connected peripherals. A deliberately broad
/// union covering Audio, HID, Heart Rate / Battery / Health Thermometer,
/// Find My, Eddystone, and Tile — common bands the user likely cares
/// about. Anything more obscure (Bluetooth Mesh, exotic Health Devices)
/// is acceptable to miss for v0.6.0.
private let kConnectedServiceUUIDs: [CBUUID] = [
    // Audio profiles
    CBUUID(string: "1108"), CBUUID(string: "110A"), CBUUID(string: "110B"),
    CBUUID(string: "110C"), CBUUID(string: "110D"), CBUUID(string: "110E"),
    CBUUID(string: "110F"), CBUUID(string: "111E"),
    // HID
    CBUUID(string: "1124"), CBUUID(string: "1812"),
    // Heart Rate, Battery, Health Thermometer
    CBUUID(string: "180D"), CBUUID(string: "180F"), CBUUID(string: "1809"),
    // Find My
    CBUUID(string: "FD5A"), CBUUID(string: "FE9F"),
    // Eddystone, Tile
    CBUUID(string: "FEAA"), CBUUID(string: "FEED"), CBUUID(string: "FEEC"),
]

/// CBCentralManager driver for the `ble-scan` subcommand. One JSON
/// object per advertisement is written to stdout, terminated by a
/// newline; the Python side reads the pipe line-by-line.
///
/// In addition to advertisement events, every ~5 s the scanner snapshots
/// `retrieveConnectedPeripherals(withServices:)` and emits one
/// `{"connected": true, ...}` JSON line per returned peripheral followed
/// by a `connected_snapshot` sentinel. This surfaces things the user is
/// actually using right now (AirPods, Magic Keyboard, Apple Watch) which
/// are not advertising and so otherwise invisible to the BLE panel.
///
/// Permission failures (`.unauthorized`) emit a single JSON error line
/// and exit code 3 so the Python poller can distinguish "no Bluetooth
/// grant" from "no devices yet" or "subprocess crashed".
final class BLEScanner: NSObject, CBCentralManagerDelegate {
    private var central: CBCentralManager!
    private var connectedTimer: DispatchSourceTimer?
    private let isoFormatter: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    func start() {
        // Run on the main queue so the run loop processes delegate
        // callbacks while the executable is parked in dispatchMain().
        central = CBCentralManager(delegate: self, queue: nil)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            // CBCentralManagerScanOptionAllowDuplicatesKey=true ensures
            // we get every advertisement, not just the first per device,
            // which is essential for tracking RSSI changes and `ad_count`.
            central.scanForPeripherals(
                withServices: nil,
                options: [CBCentralManagerScanOptionAllowDuplicatesKey: true]
            )
            startConnectedSnapshotTimer()
        case .unauthorized:
            emitBLEErrorAndExit("bluetooth unauthorized", code: 3)
        case .poweredOff:
            emitBLEErrorAndExit("bluetooth powered off", code: 4)
        case .unsupported:
            emitBLEErrorAndExit("bluetooth unsupported on this hardware", code: 5)
        case .resetting:
            connectedTimer?.cancel()
            connectedTimer = nil
            return
        case .unknown:
            // Transient — wait for the next state update.
            return
        @unknown default:
            return
        }
    }

    func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        var row: [String: Any] = [
            "ts": isoFormatter.string(from: Date()),
            "id": peripheral.identifier.uuidString,
        ]
        // CoreBluetooth uses RSSI = 127 as the documented "no reading
        // available" sentinel. Any value at or above ~0 dBm is also
        // implausible for a received-power reading. Either case: omit
        // the field so the Python side renders "?" / dim, instead of
        // letting the sentinel ride into the panel as a "very strong"
        // signal that climbs to the top of the list and corrupts the
        // diagnostic-panel Closest line.
        let rssi = RSSI.intValue
        if rssi < 0 && rssi > -200 {
            row["rssi_dbm"] = rssi
        }

        // Apple-provided local name (truthier than the cached
        // peripheral.name when the device rotates its identifier).
        if let local = advertisementData[CBAdvertisementDataLocalNameKey] as? String {
            row["name"] = local
        } else if let name = peripheral.name {
            row["name"] = name
        }

        if let connectable = advertisementData[CBAdvertisementDataIsConnectable] as? NSNumber {
            row["is_connectable"] = connectable.boolValue
        } else {
            row["is_connectable"] = false
        }

        if let services = advertisementData[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID] {
            row["service_uuids"] = services.map { $0.uuidString }
        }

        if let mfg = advertisementData[CBAdvertisementDataManufacturerDataKey] as? Data,
           mfg.count >= 2 {
            // Bluetooth SIG company IDs are little-endian uint16 in the
            // first two bytes of the manufacturer-specific payload.
            let companyID = Int(mfg[0]) | (Int(mfg[1]) << 8)
            row["manufacturer_id"] = companyID
            row["manufacturer_hex"] = mfg.map { String(format: "%02x", $0) }.joined()
        }

        // Schema-4 fields (helper v0.8.0+). Optional and additive — Python
        // tolerates absence. Surfacing more of CoreBluetooth's
        // advertisementData dict makes the rows usable as raw input for
        // downstream sensor / beacon decoders (Eddystone-URL, Xiaomi
        // MiBeacon, Govee, SwitchBot, RuuviTag) that put their payload in
        // service-data rather than manufacturer-data.

        // Service-data: {uuid_string: hex_bytes}. The CBUUID may be
        // 16-bit (Eddystone "FEAA") or 128-bit (vendor-private). Encode
        // the bytes as hex to match manufacturer_hex's format.
        if let svcData = advertisementData[CBAdvertisementDataServiceDataKey] as? [CBUUID: Data],
           !svcData.isEmpty {
            var out: [String: String] = [:]
            for (uuid, data) in svcData {
                out[uuid.uuidString] = data.map { String(format: "%02x", $0) }.joined()
            }
            row["service_data"] = out
        }

        // Tx-power-level: included by iBeacon / Eddystone-TLM and a few
        // other beacons. Consumers can use it for rough distance
        // estimation (RSSI − tx_power), or surface it as-is.
        if let txPower = advertisementData[CBAdvertisementDataTxPowerLevelKey] as? NSNumber {
            row["tx_power_dbm"] = txPower.intValue
        }

        // Solicited service UUIDs: services the peripheral wants to be
        // connected for, even when not actively advertising them. HID
        // peer-discovery and Find My peer-discovery surface here.
        if let solicited = advertisementData[CBAdvertisementDataSolicitedServiceUUIDsKey] as? [CBUUID],
           !solicited.isEmpty {
            row["solicited_service_uuids"] = solicited.map { $0.uuidString }
        }

        // Overflow service UUIDs: BLE adv frames are 31 bytes; iOS
        // spills over-budget UUIDs into a backup list. Apple Continuity
        // secondary advertisements land here.
        if let overflow = advertisementData[CBAdvertisementDataOverflowServiceUUIDsKey] as? [CBUUID],
           !overflow.isEmpty {
            row["overflow_service_uuids"] = overflow.map { $0.uuidString }
        }


        emitJSONLine(row)
    }

    /// Periodic enumeration of connected peripherals. We don't
    /// `connect()` or `readRSSI()` — both would be invasive perturbations
    /// of the user's active Bluetooth links. The list comes back without
    /// a signal reading; the Python panel renders `—` for that column.
    private func startConnectedSnapshotTimer() {
        connectedTimer?.cancel()
        connectedTimer = nil
        let timer = DispatchSource.makeTimerSource(queue: .main)
        timer.schedule(deadline: .now(), repeating: 5.0)
        timer.setEventHandler { [weak self] in
            self?.emitConnectedSnapshot()
        }
        timer.resume()
        connectedTimer = timer
    }

    private func emitConnectedSnapshot() {
        // Source the roster via IOBluetooth, NOT
        // CBCentralManager.retrieveConnectedPeripherals(...) — see the
        // import-block comment for why CoreBluetooth misses every
        // system-paired keyboard / mouse / headphone. IOBluetooth's
        // pairedDevices() roster is what System Settings sees.
        guard let paired = IOBluetoothDevice.pairedDevices()
                as? [IOBluetoothDevice] else {
            // Even an empty list is a useful signal; surface zero with
            // a sentinel so the Python panel can clear any stale rows.
            let sentinel: [String: Any] = [
                "ts": isoFormatter.string(from: Date()),
                "connected_snapshot": true,
                "count": 0,
                "ids": [String](),
            ]
            emitJSONLine(sentinel)
            return
        }

        var emittedIDs: [String] = []
        for device in paired {
            // isConnected() checks live status — paired-but-disconnected
            // headphones in the next room would otherwise pollute the
            // "what am I using right now" list.
            guard device.isConnected() else { continue }
            // The device's BT MAC is the most stable identifier we have
            // (CoreBluetooth's per-host UUIDs do not exist for
            // IOBluetooth-managed devices). Lower-case to match the
            // Python side's BSSID convention; treat as opaque string
            // identifier downstream.
            guard let addr = device.addressString else { continue }
            let id = addr.lowercased()
            emittedIDs.append(id)
            var row: [String: Any] = [
                "ts": isoFormatter.string(from: Date()),
                "connected": true,
                "id": id,
            ]
            if let name = device.name, !name.isEmpty {
                row["name"] = name
            }
            // IOBluetoothDevice exposes a "class of device" record, not
            // an iterable services list like CBPeripheral. Translate
            // the major class into the primary 16-bit service UUID for
            // that category, so the Python side's existing
            // service_category() lookup picks the connected row up
            // with the same machinery it uses for advertising rows
            // (no parallel category-hint field needed).
            if let primaryUUID = bluetoothPrimaryServiceUUID(device) {
                row["service_uuids"] = [primaryUUID]
            }
            emitJSONLine(row)
        }

        let sentinel: [String: Any] = [
            "ts": isoFormatter.string(from: Date()),
            "connected_snapshot": true,
            "count": emittedIDs.count,
            "ids": emittedIDs,
        ]
        emitJSONLine(sentinel)
    }

    /// Translate IOBluetooth's major device-class enum into the 16-bit
    /// Bluetooth SIG service UUID that the Python side's
    /// `service_category()` already maps to a category label. We pick
    /// one canonical UUID per category — this is a *display hint* for
    /// the panel, not an authoritative list of every service the
    /// peripheral exposes (we cannot enumerate that without an active
    /// GATT connection). Returns nil when the class does not map.
    private func bluetoothPrimaryServiceUUID(
        _ device: IOBluetoothDevice
    ) -> String? {
        // Framework constants are declared as Int while
        // deviceClassMajor is BluetoothDeviceClassMajor (UInt32) —
        // cast both sides to Int for the switch to accept the patterns.
        let major = Int(device.deviceClassMajor)
        switch major {
        case kBluetoothDeviceClassMajorPeripheral:
            // Keyboards, mice, joysticks. 1812 = HID Service.
            return "1812"
        case kBluetoothDeviceClassMajorAudio:
            // 110A = Audio Source. Generic enough for the panel to
            // label as "Audio".
            return "110A"
        case kBluetoothDeviceClassMajorHealth:
            // 180D = Heart Rate Service. Imperfect (Health major class
            // is broader than HR) but it is the only Health label
            // mapped in the Python catalog.
            return "180D"
        default:
            return nil
        }
    }

    private func emitJSONLine(_ row: [String: Any]) {
        guard var data = try? JSONSerialization.data(withJSONObject: row, options: []) else {
            return
        }
        data.append(0x0A)
        do {
            try FileHandle.standardOutput.write(contentsOf: data)
        } catch {
            // Broken pipe (parent closed stdout): exit cleanly instead of
            // raising an uncatchable ObjC NSFileHandleOperationException.
            exit(0)
        }
    }
}

func emitBLEErrorAndExit(_ message: String, code: Int32) -> Never {
    let payload: [String: Any] = ["error": message]
    if var data = try? JSONSerialization.data(withJSONObject: payload) {
        data.append(0x0A)
        try? FileHandle.standardOutput.write(contentsOf: data)
    }
    exit(code)
}

private var g_bleScanner: BLEScanner?

func runBLEScan() -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    let scanner = BLEScanner()
    g_bleScanner = scanner
    scanner.start()
    // Park until the parent closes the pipe (SIGPIPE) or sends SIGTERM.
    // dispatchMain() runs the main run loop forever so CoreBluetooth's
    // delegate callbacks fire.
    dispatchMain()
}
