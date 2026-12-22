import AppKit
import ScreenCaptureKit

private struct Draw {
    let phase: String
    let start: Double
}

private struct Stats {
    var ticks = 0, draws = 0, complete = 0, unreadable = 0, dropped = 0
    var endToEnd = [Double]()
    var encoding = [Double]()
    var low = 255, high = 0, means = 0, samples = 0
    var grids = Set<Int>()

    mutating func sample(_ minY: Int, _ maxY: Int, _ mean: Int, _ grid: Int) {
        low = min(low, minY)
        high = max(high, maxY)
        means += mean
        samples += 1
        grids.insert(grid)
    }

    @MainActor func report(_ phase: String) {
        let levels = samples > 0 ? "\(low)/\(means / samples)/\(high)" : "-"
        reportLine("\(phase) ticks=\(ticks) draws=\(draws) complete=\(complete) " +
              "sampled-Y-min/mean/max=\(levels) distinct-grids=\(grids.count) " +
              "unreadable=\(unreadable) dropped=\(dropped) fresh=\(endToEnd.count) " +
              "draw-to-H264-ms p50=\(percentile(endToEnd, 0.5)) p95=\(percentile(endToEnd, 0.95)) " +
              "encode-ms p50=\(percentile(encoding, 0.5)) p95=\(percentile(encoding, 0.95))")
    }
}

// All state lives on the main queue. Capture runs for less than a minute,
// so every draw has a distinct 16-bit marker, including across transitions.
private final class Pattern: NSView {
    var phase = "warmup"
    var stats = [String: Stats]()
    var pending = [Int: Draw]()
    private var sequence = 0

    override func draw(_ dirtyRect: NSRect) {
        sequence += 1
        pending[sequence] = Draw(phase: phase, start: now())
        stats[phase, default: Stats()].draws += 1
        NSColor.darkGray.setFill()
        bounds.fill()
        let strip = bounds.insetBy(dx: bounds.width * 0.1, dy: 0)
        let w = strip.width / CGFloat(Marker.columns)
        for column in 0..<Marker.columns {
            (Marker.white(column, sequence) ? NSColor.white : NSColor.black).setFill()
            NSRect(x: strip.minX + CGFloat(column) * w, y: bounds.midY - 40, width: w, height: 80).fill()
        }
    }
}

@MainActor final class Capture: NSObject, @preconcurrency SCStreamOutput, SCStreamDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 960, height: 600),
                          styleMask: [.titled, .miniaturizable], backing: .buffered, defer: false)
    private let pattern = Pattern()
    var encoder: Encoder?
    var cover: NSWindow?
    var timer: Timer?
    var stream: SCStream?
    var inFlight = 0
    var started = 0.0
    var step = -1
    var stopping = false
    private var reportedMarkerFailure = false

    func start(screen: Int?) async throws {
        window.title = "qoo capture test — switch Spaces during the manual interval"
        window.contentView = pattern
        window.center()
        if let screen {
            guard NSScreen.screens.indices.contains(screen) else { throw ProbeError("No such screen") }
            let area = NSScreen.screens[screen].visibleFrame
            window.setFrameOrigin(NSPoint(x: area.midX - window.frame.width / 2,
                                          y: area.midY - window.frame.height / 2))
        }
        window.orderFrontRegardless()
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        guard let target = content.windows.first(where: {
            $0.windowID == CGWindowID(window.windowNumber) && $0.owningApplication?.processID == getpid()
        }) else { throw ProbeError("Fixture missing from ScreenCaptureKit") }
        let config = SCStreamConfiguration()
        config.ignoreShadowsSingleWindow = true
        config.scalesToFit = true
        config.showsCursor = false
        config.queueDepth = 3
        config.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        config.width = Int(target.frame.width) * 2
        config.height = Int(target.frame.height) * 2
        reportLine("window-pt=\(target.frame.size) scale=\(window.backingScaleFactor) " +
              "content-pt=\(pattern.bounds.size) capture-px=\(config.width)x\(config.height)")
        encoder = try Encoder(width: config.width, height: config.height)
        let filter = SCContentFilter(desktopIndependentWindow: target)
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        self.stream = stream
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
        try await stream.startCapture()
        started = now()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [self] _ in
            MainActor.assumeIsolated { tick() }
        }
    }

    private func tick() {
        var next = Int((now() - started) / 4)
        if step == 0 && next > 0 && !hasBaseline { next = 7 }
        if next != step {
            step = next
            switch step {
            case 0: break
            case 1:
                let panel = NSWindow(contentRect: window.frame.insetBy(dx: -10, dy: -10),
                                     styleMask: .borderless, backing: .buffered, defer: false)
                panel.backgroundColor = .gray
                panel.orderFrontRegardless()
                cover = panel
            case 2:
                cover?.orderOut(nil)
                window.miniaturize(nil)
            case 3: window.deminiaturize(nil)
            case 4: reportLine("Manual interval (12 seconds). Switch Space and return.")
            case 5, 6: break
            default:
                timer?.invalidate()
                stopping = true
                Task { @MainActor in
                    do {
                        try await stream?.stopCapture()
                        try encoder?.finish()
                        DispatchQueue.main.async { self.report() }
                    } catch { finish("Stop capture failed — \(error)") }
                }
                return
            }
        }
        let label = ["visible", "covered", "minimized", "restored", "manual"][min(4, step)]
        let phase = "\(label) mini=\(window.isMiniaturized) active-space=\(window.isOnActiveSpace) " +
                    "visible=\(window.occlusionState.contains(.visible))"
        if phase != pattern.phase { reportLine(phase) }
        pattern.phase = phase
        pattern.stats[phase, default: Stats()].ticks += 1
        pattern.needsDisplay = true
    }

    private var hasBaseline: Bool {
        pattern.stats.contains(where: {
            $0.key.hasPrefix("visible ") && $0.key.contains("visible=true") && !$0.value.endToEnd.isEmpty
        })
    }

    private func report() {
        for key in pattern.stats.keys.sorted() { pattern.stats[key]?.report(key) }
        guard hasBaseline else { finish("No visible baseline. Stopped before testing hidden windows."); return }
        finish(nil)
    }

    func finish(_ error: String?) {
        timer?.invalidate()
        timer = nil
        cover?.orderOut(nil)
        window.orderOut(nil)
        stream = nil
        if bundledProbe { ProbeApp.shared.finish(error ?? "Capture complete.") }
        else if let error { fail(error) }
        else { exit(0) }
    }

    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) {
        let message = "Stream stopped — \(error)"
        Task { @MainActor in
            guard !self.stopping else { return }
            self.stopping = true
            self.finish(message)
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard !stopping, type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]],
              let status = attachments.first?[.status] as? Int,
              SCFrameStatus(rawValue: status) == .complete, let frame = sample.imageBuffer,
              let encoder else { return }
        let phase = pattern.phase
        pattern.stats[phase, default: Stats()].complete += 1
        if pattern.stats[phase]?.complete == 1, let info = attachments.first {
            let rect = (info[.contentRect] as? NSDictionary).flatMap { CGRect(dictionaryRepresentation: $0) }
            let size = rect.map { String(describing: $0.size) } ?? "unknown"
            let origin = rect.map { String(describing: $0.origin) } ?? "unknown"
            let scale = (info[.scaleFactor] as? NSNumber)?.stringValue ?? "unknown"
            let fit = (info[.contentScale] as? NSNumber)?.stringValue ?? "unknown"
            reportLine("frame-px=\(CVPixelBufferGetWidth(frame))x\(CVPixelBufferGetHeight(frame)) " +
                       "content-pt=\(size) origin-pt=\(origin) scale=\(scale) content-scale=\(fit)")
        }
        let scan = Marker.read(frame) { low, high, mean, grid in
            self.pattern.stats[phase, default: Stats()].sample(low, high, mean, grid)
        }
        guard case let .counter(id) = scan else {
            pattern.stats[phase, default: Stats()].unreadable += 1
            if !reportedMarkerFailure {
                reportedMarkerFailure = true
                let format = String(CVPixelBufferGetPixelFormatType(frame), radix: 16)
                reportLine("marker=\(scan) format=0x\(format) frame-px=\(CVPixelBufferGetWidth(frame))x\(CVPixelBufferGetHeight(frame))")
            }
            return
        }
        guard let draw = pattern.pending.removeValue(forKey: id), draw.phase == phase else { return }
        guard inFlight < 2 else {
            pattern.stats[phase, default: Stats()].dropped += 1
            return
        }
        inFlight += 1
        let sent = now()
        do {
            try encoder.submit(frame, pts: sample.presentationTimeStamp) { [self] encoded in
                let ok = encoded != nil
                let end = now()
                DispatchQueue.main.async { [self] in
                    inFlight -= 1
                    if ok {
                        pattern.stats[phase, default: Stats()].endToEnd.append(end - draw.start)
                        pattern.stats[phase, default: Stats()].encoding.append(end - sent)
                    } else {
                        pattern.stats[phase, default: Stats()].dropped += 1
                    }
                }
            }
        } catch {
            inFlight -= 1
            stopping = true
            stream.stopCapture { _ in }
            finish(String(describing: error))
        }
    }
}

@MainActor func runCapture(screen: Int?) {
    guard CGPreflightScreenCaptureAccess() else { fail("Screen Recording is required for capture") }
    setbuf(stdout, nil)
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    Task { @MainActor in
        do { try await Capture().start(screen: screen) }
        catch { fail("Start capture: \(error)") }
    }
    app.run()
}
