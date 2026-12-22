import AppKit
@preconcurrency import ScreenCaptureKit

// Keep only the newest capture, including while waiting for SHOWN. An
// unchanged image can be re-encoded on REDRAW without a new desktop frame.
@MainActor final class FramePump {
    let session: WindowSession
    let failed: (Error) -> Void
    private let makeEncoder: (Pixels) throws -> PictureEncoder
    private var encoder: PictureEncoder?
    private var retried = false
    private var dropsSince: TimeInterval?
    private var latest: (CVPixelBuffer, UInt64)?
    private var pending = false
    private var encoding = false
    private var first = true
    private var pts: Int64 = 0
    private var submittedAt: TimeInterval?

    init(_ session: WindowSession,
         makeEncoder: @escaping (Pixels) throws -> PictureEncoder = {
             try Encoder(width: $0.width, height: $0.height)
         }, failed: @escaping (Error) -> Void) {
        self.session = session
        self.makeEncoder = makeEncoder
        self.failed = failed
    }

    func reset() {
        pts += 1
        submittedAt = nil
        encoding = false
        encoder = nil
        retried = false
        dropsSince = nil
        first = true
        latest = nil
        pending = false
    }

    func accept(_ buffer: CVPixelBuffer) {
        guard let pixels = session.pixels, CVPixelBufferGetWidth(buffer) == pixels.width,
              CVPixelBufferGetHeight(buffer) == pixels.height else { return }
        latest = (buffer, UInt64(ProcessInfo.processInfo.systemUptime * 1_000_000))
        pending = true
        sendIfReady()
    }

    func resend() {
        if latest != nil { pending = true }
        sendIfReady()
    }

    func checkTimeout() {
        guard let submittedAt, ProcessInfo.processInfo.systemUptime - submittedAt >= 3 else { return }
        pts += 1 // ignore a late callback
        completed(nil, token: session.generation, captured: 0, force: true)
    }

    func sendIfReady() {
        guard pending, !encoding, session.ready, let pixels = session.pixels,
              let (frame, captured) = latest else { return }
        pending = false
        encoding = true
        let token = session.generation
        let force = first || session.needsKey
        pts += 1
        let submission = pts
        submittedAt = ProcessInfo.processInfo.systemUptime
        do {
            if encoder == nil { encoder = try makeEncoder(pixels) }
            try encoder?.encode(frame, pts: CMTime(value: pts, timescale: 60), forceKey: force) { [self] result in
                let unit: AccessUnit?
                let dropped: Bool
                switch result {
                case .picture(let sample): unit = try? AccessUnit(sample: sample); dropped = false
                case .dropped: unit = nil; dropped = true
                case .failed: unit = nil; dropped = false
                }
                DispatchQueue.main.async { [self] in
                    guard submission == pts else { return }
                    completed(unit, token: token, captured: captured, force: force, dropped: dropped)
                }
            }
        } catch { completed(nil, token: token, captured: captured, force: force) }
    }

    private func completed(_ unit: AccessUnit?, token: UInt64, captured: UInt64, force: Bool,
                           dropped: Bool = false) {
        submittedAt = nil
        encoding = false
        guard token == session.generation else {
            first = true
            sendIfReady()
            return
        }
        do {
            guard let unit, !force || unit.key else {
                let now = ProcessInfo.processInfo.systemUptime
                if dropped && dropsSince == nil { dropsSince = now }
                if !dropped || now - (dropsSince ?? now) >= 3 {
                    dropsSince = nil
                    guard !retried else { return try session.failedEncoding() }
                    retried = true
                    encoder = nil
                    first = true
                }
                // A busy encoder may drop a good frame. Retry the newest
                // capture even if the desktop has stopped changing.
                pending = true
                let retry = pts
                DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(33)) { [weak self] in
                    guard let self, retry == self.pts else { return }
                    self.sendIfReady()
                }
                return
            }
            try session.publish(unit, captured: captured, generation: token)
            dropsSince = nil
            retried = false
            first = false
            sendIfReady()
        } catch { failed(error) }
    }
}

@MainActor final class WindowCapture: NSObject, @preconcurrency SCStreamOutput, SCStreamDelegate {
    private let filter: SCContentFilter
    private let selected: SCWindow
    private let session: WindowSession
    private let pump: FramePump
    private var stream: SCStream?
    private var changing = false
    private var revision = 0
    private var configured = -1
    private var awaitingFrame = false
    private var lastContentSize: CGSize?
    private let failed: (Error) -> Void

    init(filter: SCContentFilter, window: SCWindow, session: WindowSession,
         failed: @escaping (Error) -> Void) {
        self.filter = filter
        selected = window
        self.session = session
        self.failed = failed
        pump = FramePump(session, failed: failed)
        super.init()
        session.configure = { [weak self] _ in self?.reconfigure() }
        session.pictureDue = { [weak self] resend in
            if resend { self?.pump.resend() }
            else { self?.pump.sendIfReady() }
        }
    }

    func matches(_ window: SCWindow) -> Bool {
        window.windowID == selected.windowID &&
            window.owningApplication?.processID == selected.owningApplication?.processID
    }

    // Look up only the local selection. Never follow a recycled id to a
    // different process or broaden the filter when a window disappears.
    func refresh() throws {
        pump.checkTimeout()
        guard !session.peer.ended else { return }
        guard let rows = CGWindowListCopyWindowInfo(.optionIncludingWindow, selected.windowID)
                as? [[String: Any]], let row = rows.first,
              let app = selected.owningApplication,
              row[kCGWindowOwnerPID as String] as? pid_t == app.processID,
              let bounds = row[kCGWindowBounds as String] as? NSDictionary,
              let rect = CGRect(dictionaryRepresentation: bounds) else {
            try session.end("The window was closed on the Mac", code: 0)
            return
        }
        let title = row[kCGWindowName as String] as? String ?? selected.title ?? app.applicationName
        try session.update(WindowInfo(points: rect.size, title: title))
    }

    func stop() {
        pump.reset()
        let old = stream
        stream = nil
        old?.stopCapture { _ in }
    }

    private func reconfigure(restart: Bool = false) {
        revision += 1
        pump.reset()
        awaitingFrame = false
        guard !changing else { return }
        changing = true
        Task { @MainActor [self] in
            defer { changing = false }
            do {
                if restart, let old = stream {
                    stream = nil
                    try await old.stopCapture()
                }
                while configured != revision && !session.peer.ended {
                    let next = revision
                    if let pixels = session.pixels {
                        let config = SCStreamConfiguration()
                        config.ignoreShadowsSingleWindow = true
                        config.showsCursor = false
                        config.scalesToFit = true
                        config.preservesAspectRatio = false
                        config.capturesAudio = false
                        config.queueDepth = 5
                        config.minimumFrameInterval = CMTime(value: 1, timescale: 60)
                        config.width = pixels.width
                        config.height = pixels.height
                        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
                        if let stream {
                            awaitingFrame = true
                            try await stream.updateConfiguration(config)
                            // A still window may not emit another frame on a
                            // configuration update. Restart only once per change.
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                                guard let self, next == self.revision, self.awaitingFrame,
                                      !self.session.peer.ended, self.session.pixels != nil else { return }
                                self.reconfigure(restart: true)
                            }
                        } else {
                            let capture = SCStream(filter: filter, configuration: config, delegate: self)
                            stream = capture
                            try capture.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
                            try await capture.startCapture()
                        }
                    } else if let old = stream {
                        stream = nil
                        try await old.stopCapture()
                    }
                    configured = next
                }
            } catch { failed(error) }
        }
    }

    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) {
        Task { @MainActor in
            if self.stream === stream { self.failed(error) }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard self.stream === stream, type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]], let status = attachments.first?[.status] as? Int,
              SCFrameStatus(rawValue: status) == .complete, let frame = sample.imageBuffer else { return }
        if let dictionary = attachments.first?[.contentRect] as? NSDictionary,
           let rect = CGRect(dictionaryRepresentation: dictionary), rect.size != lastContentSize {
            lastContentSize = rect.size
            do { try refresh() } catch { failed(error); return }
        }
        guard let expected = session.pixels, CVPixelBufferGetWidth(frame) == expected.width,
              CVPixelBufferGetHeight(frame) == expected.height else { return }
        awaitingFrame = false
        pump.accept(frame)
    }
}
