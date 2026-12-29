// Remote-camera capture subcommands (`camsnap`, `camstream`).

import AVFoundation
import Cocoa
import CoreImage
import Foundation

private var g_camSession: AVCaptureSession?
private var g_camStreamer: CamStreamer?

// ---- camsnap: one-shot camera still (remote-camera session) ------------
// Grabs a frame off an AVCaptureVideoDataOutput. AVFoundation's camera TCC
// behaves like CoreBluetooth's (checks the responsible app's Info.plist),
// so this takes the same disclaim hop as ble-scan. It discards the first
// ~warmup seconds of frames: a freshly-opened session's early frames are
// dark/underexposed because auto-exposure + white-balance haven't converged
// yet, and since each camsnap cold-starts the camera EVERY frame would be
// that dark first frame otherwise.

private let kCamSnapWarmup: TimeInterval = 0.7

private final class CamSnapGrabber: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let ready = DispatchSemaphore(value: 0)
    private let ciContext = CIContext()
    private let warmup: TimeInterval
    private var firstFrameAt: Date?
    private(set) var image: CGImage?

    init(warmup: TimeInterval) {
        self.warmup = warmup
    }

    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        guard image == nil,
            let pixels = CMSampleBufferGetImageBuffer(sampleBuffer)
        else { return }
        let now = Date()
        if firstFrameAt == nil { firstFrameAt = now }
        // Let auto-exposure / white-balance settle before grabbing.
        if now.timeIntervalSince(firstFrameAt!) < warmup { return }
        let ci = CIImage(cvPixelBuffer: pixels)
        if let cg = ciContext.createCGImage(ci, from: ci.extent) {
            image = cg
            ready.signal()
        }
    }
}

private func camSnapDownscale(_ image: CGImage, _ maxW: Int, _ maxH: Int) -> CGImage? {
    guard maxW > 0, maxH > 0, image.width > 0, image.height > 0 else { return image }
    // Preserve aspect ratio within (maxW, maxH) rather than stretching
    // e.g. 16:9 webcams into 4:3 boxes.
    let scale = min(Double(maxW) / Double(image.width), Double(maxH) / Double(image.height))
    guard scale < 1.0 else { return image }
    let w = max(1, Int((Double(image.width) * scale).rounded()))
    let h = max(1, Int((Double(image.height) * scale).rounded()))
    let space = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
        space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { return image }
    ctx.interpolationQuality = .medium
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    return ctx.makeImage() ?? image
}

func runCamSnapAndExit(args: [String]) -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    var wantW: Int?
    var wantH: Int?
    var quality = 0.6
    var i = 0
    while i < args.count {
        switch args[i] {
        case "--width": if i + 1 < args.count { wantW = Int(args[i + 1]); i += 1 }
        case "--height": if i + 1 < args.count { wantH = Int(args[i + 1]); i += 1 }
        case "--quality":
            if i + 1 < args.count, let q = Double(args[i + 1]) { quality = q; i += 1 }
        default: break
        }
        i += 1
    }

    switch AVCaptureDevice.authorizationStatus(for: .video) {
    case .authorized:
        break
    case .restricted:
        emitBLEErrorAndExit("camera restricted", code: 5)
    case .denied:
        emitBLEErrorAndExit("camera denied", code: 3)
    case .notDetermined:
        // Foreground first run (via `companion camera on`) can surface the
        // prompt; a headless daemon can't, so it just resolves denied.
        let sema = DispatchSemaphore(value: 0)
        var granted = false
        AVCaptureDevice.requestAccess(for: .video) { ok in
            granted = ok
            sema.signal()
        }
        if sema.wait(timeout: .now() + 30) == .timedOut {
            emitBLEErrorAndExit("camera permission timeout", code: 3)
        }
        if !granted { emitBLEErrorAndExit("camera denied", code: 3) }
    @unknown default:
        emitBLEErrorAndExit("camera auth unknown", code: 2)
    }

    guard let device = AVCaptureDevice.default(for: .video),
        let input = try? AVCaptureDeviceInput(device: device)
    else {
        emitBLEErrorAndExit("no camera device", code: 2)
    }
    let session = AVCaptureSession()
    session.sessionPreset = .photo
    guard session.canAddInput(input) else {
        emitBLEErrorAndExit("cannot add camera input", code: 2)
    }
    session.addInput(input)

    let output = AVCaptureVideoDataOutput()
    output.videoSettings = [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
    ]
    let grabber = CamSnapGrabber(warmup: kCamSnapWarmup)
    output.setSampleBufferDelegate(grabber, queue: DispatchQueue(label: "dev.diting.camsnap"))
    guard session.canAddOutput(output) else {
        emitBLEErrorAndExit("cannot add camera output", code: 2)
    }
    session.addOutput(output)

    session.startRunning()
    // Wait bounded for a settled frame (after the warm-up discard window).
    if grabber.ready.wait(timeout: .now() + 6) == .timedOut {
        session.stopRunning()
        emitBLEErrorAndExit("camera frame timeout", code: 2)
    }
    session.stopRunning()

    guard var cg = grabber.image else {
        emitBLEErrorAndExit("no frame captured", code: 2)
    }
    if let tw = wantW, let th = wantH {
        cg = camSnapDownscale(cg, tw, th) ?? cg
    }
    let rep = NSBitmapImageRep(cgImage: cg)
    guard let jpeg = rep.representation(
        using: .jpeg, properties: [.compressionFactor: max(0.1, min(1.0, quality))]
    ) else {
        emitBLEErrorAndExit("jpeg encode failed", code: 2)
    }
    let payload: [String: Any] = [
        "schema": 1,
        "fmt": "jpeg",
        "w": cg.width,
        "h": cg.height,
        "b64": jpeg.base64EncodedString(),
    ]
    if var data = try? JSONSerialization.data(withJSONObject: payload) {
        data.append(0x0A)
        try? FileHandle.standardOutput.write(contentsOf: data)
    }
    exit(0)
}

// ---- camstream: continuous stills (smooth remote-camera preview) --------
// Opens the camera ONCE, warms up ONCE, then emits throttled JPEG frames as
// JSON Lines until the parent closes the pipe / SIGTERM — avoiding the
// per-frame cold-start + warm-up of camsnap so the preview is smooth.

private let kCamStreamInterval: TimeInterval = 0.25  // ~4 fps default

private final class CamStreamer: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let ciContext = CIContext()
    private let warmup: TimeInterval
    private let interval: TimeInterval
    private let quality: Double
    private let wantW: Int?
    private let wantH: Int?
    private var firstFrameAt: Date?
    private var lastEmit: Date?

    init(warmup: TimeInterval, interval: TimeInterval, quality: Double, wantW: Int?, wantH: Int?) {
        self.warmup = warmup
        self.interval = interval
        self.quality = quality
        self.wantW = wantW
        self.wantH = wantH
    }

    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        autoreleasepool {
            guard let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
            let now = Date()
            if firstFrameAt == nil { firstFrameAt = now }
            if now.timeIntervalSince(firstFrameAt!) < warmup { return }  // warm up once
            if let last = lastEmit, now.timeIntervalSince(last) < interval { return }  // throttle
            let ci = CIImage(cvPixelBuffer: pixels)
            guard var cg = ciContext.createCGImage(ci, from: ci.extent) else { return }
            if let tw = wantW, let th = wantH { cg = camSnapDownscale(cg, tw, th) ?? cg }
            let rep = NSBitmapImageRep(cgImage: cg)
            guard let jpeg = rep.representation(
                using: .jpeg, properties: [.compressionFactor: max(0.1, min(1.0, quality))]
            ) else { return }
            let payload: [String: Any] = [
                "schema": 1, "fmt": "jpeg", "w": cg.width, "h": cg.height,
                "b64": jpeg.base64EncodedString(),
            ]
            if var data = try? JSONSerialization.data(withJSONObject: payload) {
                data.append(0x0A)
                do {
                    try FileHandle.standardOutput.write(contentsOf: data)
                } catch {
                    exit(0)
                }
            }
            lastEmit = now
        }
    }
}

func runCamStreamAndExit(args: [String]) -> Never {
    if ProcessInfo.processInfo.environment[kDisclaimEnv] == nil {
        reExecWithDisclaimedResponsibility()
    }
    var wantW: Int?
    var wantH: Int?
    var quality = 0.5
    var interval = kCamStreamInterval
    var i = 0
    while i < args.count {
        switch args[i] {
        case "--width": if i + 1 < args.count { wantW = Int(args[i + 1]); i += 1 }
        case "--height": if i + 1 < args.count { wantH = Int(args[i + 1]); i += 1 }
        case "--quality":
            if i + 1 < args.count, let q = Double(args[i + 1]) { quality = q; i += 1 }
        case "--interval":
            if i + 1 < args.count, let v = Double(args[i + 1]), v > 0 { interval = v; i += 1 }
        default: break
        }
        i += 1
    }

    switch AVCaptureDevice.authorizationStatus(for: .video) {
    case .authorized:
        break
    case .restricted:
        emitBLEErrorAndExit("camera restricted", code: 5)
    case .denied:
        emitBLEErrorAndExit("camera denied", code: 3)
    case .notDetermined:
        let sema = DispatchSemaphore(value: 0)
        var granted = false
        AVCaptureDevice.requestAccess(for: .video) { ok in
            granted = ok
            sema.signal()
        }
        if sema.wait(timeout: .now() + 30) == .timedOut {
            emitBLEErrorAndExit("camera permission timeout", code: 3)
        }
        if !granted { emitBLEErrorAndExit("camera denied", code: 3) }
    @unknown default:
        emitBLEErrorAndExit("camera auth unknown", code: 2)
    }

    guard let device = AVCaptureDevice.default(for: .video),
        let input = try? AVCaptureDeviceInput(device: device)
    else {
        emitBLEErrorAndExit("no camera device", code: 2)
    }
    let session = AVCaptureSession()
    // A moderate preset streams far cheaper than full .photo resolution.
    session.sessionPreset = .high
    guard session.canAddInput(input) else {
        emitBLEErrorAndExit("cannot add camera input", code: 2)
    }
    session.addInput(input)

    let output = AVCaptureVideoDataOutput()
    output.videoSettings = [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
    ]
    output.alwaysDiscardsLateVideoFrames = true
    let streamer = CamStreamer(
        warmup: kCamSnapWarmup, interval: interval, quality: quality,
        wantW: wantW, wantH: wantH
    )
    output.setSampleBufferDelegate(streamer, queue: DispatchQueue(label: "dev.diting.camstream"))
    guard session.canAddOutput(output) else {
        emitBLEErrorAndExit("cannot add camera output", code: 2)
    }
    session.addOutput(output)

    g_camSession = session
    g_camStreamer = streamer
    session.startRunning()
    // Park forever emitting frames; the parent closing the pipe (SIGPIPE) or
    // SIGTERM ends us — same lifecycle as ble-scan.
    dispatchMain()
}

