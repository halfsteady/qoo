import AppKit
@preconcurrency import ScreenCaptureKit

// Keep only the newest capture, including while waiting for SHOWN. An
// unchanged image can be re-encoded on REDRAW without a new desktop frame.
@MainActor final class FramePump {
    let session: WindowSession
    let failed: (Error) -> Void
    private let makeEncoder: (Pixels) throws -> PictureEncoder
    private var preparation = WindowPixels()
    private var encoder: PictureEncoder?
    private var retried = false
    private var dropsSince: TimeInterval?
    private var unavailableDelay = 0
    var schedule: (Int, @escaping @MainActor () -> Void) -> Void = { delay, retry in
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(delay), execute: retry)
    }
    private var latest: (CVPixelBuffer, UInt64)?
    private var pending = false
    private var busy = false
    private var first = true
    private var pts: Int64 = 0
    private var submittedAt: TimeInterval?

    init(_ session: WindowSession,
         makeEncoder: @escaping (Pixels) throws -> PictureEncoder = {
             try Encoder(width: $0.width, height: $0.height, sRGB: true)
         }, failed: @escaping (Error) -> Void) {
        self.session = session
        self.makeEncoder = makeEncoder
        self.failed = failed
    }

    func reset() {
        pts += 1
        submittedAt = nil
        busy = false
        encoder = nil
        preparation = WindowPixels()
        retried = false
        dropsSince = nil
        unavailableDelay = 0
        first = true
        latest = nil
        pending = false
    }

    func accept(_ buffer: CVPixelBuffer) {
        guard let pixels = session.layout?.source, CVPixelBufferGetWidth(buffer) == pixels.width,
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
        guard pending, !busy, session.ready, let layout = session.layout,
              let (frame, captured) = latest else { return }
        pending = false
        busy = true
        let token = session.generation
        let force = first || session.needsKey
        pts += 1
        let submission = pts
        submittedAt = ProcessInfo.processInfo.systemUptime
        do {
            if encoder == nil { encoder = try makeEncoder(layout.coded) }
            let prepared = try preparation.prepare(frame, layout: layout)
            try encoder?.encode(prepared, pts: CMTime(value: pts, timescale: 60), forceKey: force) { [self] result in
                let unit: AccessUnit?
                let issue: Issue
                switch result {
                case .picture(let sample): unit = try? AccessUnit(sample: sample); issue = .other
                case .dropped: unit = nil; issue = .dropped
                case .unavailable: unit = nil; issue = .unavailable
                case .failed: unit = nil; issue = .other
                }
                DispatchQueue.main.async { [self] in
                    guard submission == pts else { return }
                    completed(unit, token: token, captured: captured, force: force, issue: issue)
                }
            }
        } catch EncoderError.unavailable {
            completed(nil, token: token, captured: captured, force: force, issue: .unavailable)
        } catch { completed(nil, token: token, captured: captured, force: force) }
    }

    private enum Issue { case dropped, unavailable, other }

    private func completed(_ unit: AccessUnit?, token: UInt64, captured: UInt64, force: Bool,
                           issue: Issue = .other) {
        submittedAt = nil
        busy = false
        guard token == session.generation else {
            first = true
            sendIfReady()
            return
        }
        do {
            guard let unit, !force || unit.key else {
                if issue == .unavailable {
                    // A session slot may be occupied at every resolution.
                    // Keep the last displayed picture and force a key on wake.
                    if unavailableDelay == 0 { try session.waitingForEncoder() }
                    unavailableDelay = min(2000, max(100, unavailableDelay * 2))
                    dropsSince = nil
                    encoder = nil
                    first = true
                } else {
                    unavailableDelay = 0
                    let now = ProcessInfo.processInfo.systemUptime
                    if issue == .dropped && dropsSince == nil { dropsSince = now }
                    if issue != .dropped || now - (dropsSince ?? now) >= 3 {
                        dropsSince = nil
                        guard !retried else { return try session.failedEncoding() }
                        retried = true
                        encoder = nil
                        first = true
                    }
                }
                // A busy encoder may drop a good frame. Retry the newest
                // capture even if the desktop has stopped changing.
                pending = true
                // New captures and SHOWN must not bypass the retry delay.
                // Keep only the newest image and invalidate on reset().
                busy = true
                let retry = pts
                schedule(max(33, unavailableDelay)) { [weak self] in
                    guard let self, retry == self.pts else { return }
                    self.busy = false
                    self.sendIfReady()
                }
                return
            }
            try session.publish(unit, captured: captured, generation: token)
            dropsSince = nil
            unavailableDelay = 0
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
    private var freshRevision: Int?
    private var measureCorner = false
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
        guard !session.ended else { return }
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

    func checkTimeout() { pump.checkTimeout() }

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
            var configuringBGRA = false
            do {
                if restart, let old = stream {
                    stream = nil
                    try await old.stopCapture()
                }
                while configured != revision && !session.ended {
                    let next = revision
                    configuringBGRA = session.useBGRA && session.layout != nil
                    if let pixels = session.layout?.source {
                        let config = SCStreamConfiguration()
                        config.ignoreShadowsSingleWindow = true
                        config.showsCursor = false
                        config.scalesToFit = true
                        config.preservesAspectRatio = false
                        config.capturesAudio = false
                        if session.managed { config.includeChildWindows = false }
                        config.queueDepth = session.managed ? 3 : 5
                        config.minimumFrameInterval = CMTime(value: 1, timescale: 60)
                        config.width = pixels.width
                        config.height = pixels.height
                        config.shouldBeOpaque = false
                        config.colorSpaceName = CGColorSpace.sRGB
                        if !session.useBGRA { config.colorMatrix = kCVImageBufferYCbCrMatrix_ITU_R_709_2 }
                        config.pixelFormat = session.useBGRA ? kCVPixelFormatType_32BGRA
                            : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
                        awaitingFrame = true
                        measureCorner = session.useBGRA
                        let updating = stream != nil
                        freshRevision = updating ? nil : next
                        if let stream {
                            try await stream.updateConfiguration(config)
                        } else {
                            let capture = SCStream(filter: filter, configuration: config, delegate: self)
                            stream = capture
                            try capture.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
                            try await capture.startCapture()
                            if session.ended || stream !== capture {
                                try? await capture.stopCapture()
                                // A delegate failure can have requested a
                                // fallback while startCapture was pending.
                                changing = false
                                if !session.ended && revision != next { reconfigure() }
                                return
                            }
                        }
                        // An update of a still window may need one restart.
                        // Silence on a new stream is normal while minimized.
                        if updating {
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                                guard let self, next == self.revision, self.awaitingFrame,
                                      !self.session.ended, self.session.pixels != nil else { return }
                                self.reconfigure(restart: true)
                            }
                        }
                    } else if let old = stream {
                        stream = nil
                        try await old.stopCapture()
                    }
                    configured = next
                }
                changing = false
            } catch {
                changing = false
                if configuringBGRA && !session.useBGRA && !session.ended {
                    // The delegate already switched to NV12 while the
                    // configuration call was outstanding. Apply it now.
                    reconfigure()
                } else { streamFailed(error) }
            }
        }
    }

    private func streamFailed(_ error: Error) {
        guard !session.ended else { return }
        guard session.useBGRA, let issue = error as? SCStreamError, issue.code == .invalidParameter
        else { failed(error); return }
        stop()
        do { try session.useVideoRange() }
        catch { failed(error) }
    }

    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) {
        Task { @MainActor in
            if self.stream === stream { self.streamFailed(error) }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard self.stream === stream, !session.ended, type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]], let status = attachments.first?[.status] as? Int,
              SCFrameStatus(rawValue: status) == .complete, let frame = sample.imageBuffer else { return }
        if let dictionary = attachments.first?[.contentRect] as? NSDictionary,
           let rect = CGRect(dictionaryRepresentation: dictionary), rect.size != lastContentSize {
            lastContentSize = rect.size
            if !session.managed {
                do { try refresh() } catch { failed(error); return }
            }
        }
        guard let expected = session.layout?.source else { return }
        guard CVPixelBufferGetWidth(frame) == expected.width, CVPixelBufferGetHeight(frame) == expected.height,
              CVPixelBufferGetPixelFormatType(frame) == (session.useBGRA ? kCVPixelFormatType_32BGRA
                  : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) else {
            // A complete mismatched frame on a fresh stream is evidence
            // of an unsupported format. Updates can have old frames in flight.
            if session.useBGRA, awaitingFrame, freshRevision == revision {
                do { try session.useVideoRange() } catch { failed(error) }
            }
            return
        }
        awaitingFrame = false
        if measureCorner, let points = session.points {
            measureCorner = false
            do { try session.measuredCorner(WindowPixels.corner(frame, points: points)) }
            catch { failed(error); return }
        }
        pump.accept(frame)
    }
}
