import AppKit
import Carbon.HIToolbox

// Each peer is a direct child, launched from this exact bundle, with one
// example window. No external PID, script, address or input text is accepted.
@MainActor private final class FrontPeer {
    let process = Process()
    private let input = Pipe(), output = Pipe()
    private var window: UInt32?
    private var response: CheckedContinuation<FrontReading, Error>?
    private var serial = 0
    private var closed = false

    init(swift: Bool, second: Bool) throws {
        process.executableURL = Bundle.main.executableURL
        process.arguments = ["--front-example", swift ? "swiftui" : "appkit", second ? "B" : "A"]
        process.standardInput = input
        process.standardOutput = output
        try process.run()
        receive(FrontReading.self, from: output.fileHandleForReading) { [weak self] reading in
            guard let self else { return }
            guard let reading, self.window == nil || self.window == reading.window else {
                self.close()
                return
            }
            self.window = reading.window
            self.response?.resume(returning: reading)
            self.response = nil
        }
    }

    func close() {
        guard !closed else { return }
        closed = true
        response?.resume(throwing: FrontReport.Stop.fixture)
        response = nil
        try? input.fileHandleForWriting.close()
        if process.isRunning { process.terminate() }
    }

    func ask(_ message: FrontCommand) async throws -> FrontReading {
        guard !closed, process.isRunning, response == nil else { throw FrontReport.Stop.fixture }
        serial += 1
        let request = serial
        let reply: FrontReading = try await withCheckedThrowingContinuation { continuation in
            response = continuation
            do { try send(message, to: input.fileHandleForWriting) }
            catch { close(); return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
                guard let self, self.serial == request, self.response != nil else { return }
                self.response?.resume(throwing: FrontReport.Stop.timeout)
                self.response = nil
            }
        }
        guard !reply.unexpected else { throw FrontReport.Stop.manualInput }
        return reply
    }

    func app() throws -> NSRunningApplication {
        guard process.isRunning, let app = NSRunningApplication(processIdentifier: process.processIdentifier),
              !app.isTerminated, FixtureFocus.sameExecutable(app.executableURL, Bundle.main.executableURL)
        else { throw FrontReport.Stop.fixture }
        return app
    }

    func bounds() throws -> CGRect {
        let running = try app()
        guard let window, window != 0,
              let rows = CGWindowListCopyWindowInfo(.optionIncludingWindow, window) as? [[String: Any]],
              let row = rows.first,
              row[kCGWindowOwnerPID as String] as? pid_t == running.processIdentifier,
              row[kCGWindowNumber as String] as? UInt32 == window,
              row[kCGWindowIsOnscreen as String] as? Bool == true,
              let frame = row[kCGWindowBounds as String] as? NSDictionary,
              let rect = CGRect(dictionaryRepresentation: frame) else { throw FrontReport.Stop.fixture }
        return rect
    }

    func post(_ step: FrontStep, tag: Int64, reading: FrontReading, other: FrontPeer) throws {
        let frame = try bounds()
        guard reading.ready, reading.window == window, reading.inside(frame) else { throw FrontReport.Stop.focus }
        var events = [CGEvent]()
        for part in step.parts {
            let event: CGEvent?
            switch part {
            case let .left(down, count):
                event = CGEvent(mouseEventSource: nil, mouseType: down ? .leftMouseDown : .leftMouseUp,
                                mouseCursorPosition: down ? reading.start : reading.end, mouseButton: .left)
                event?.setIntegerValueField(.mouseEventClickState, value: Int64(count))
            case let .move(index):
                let p = CGPoint(x: reading.start.x + (reading.end.x - reading.start.x) * CGFloat(index) / 3,
                                y: reading.start.y)
                event = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged,
                                mouseCursorPosition: p, mouseButton: .left)
            case let .right(down):
                event = CGEvent(mouseEventSource: nil, mouseType: down ? .rightMouseDown : .rightMouseUp,
                                mouseCursorPosition: reading.start, mouseButton: .right)
                event?.setIntegerValueField(.mouseEventClickState, value: 1)
            case .wheel:
                event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                                wheel1: -100, wheel2: 0, wheel3: 0)
                event?.location = reading.start
            case let .key(down):
                event = CGEvent(keyboardEventSource: nil, virtualKey: step == .letter ? 12 : 0, keyDown: down)
                if step == .letter { event?.keyboardSetUnicodeString(stringLength: 1, unicodeString: [0x71]) }
            }
            guard let event else { throw FrontReport.Stop.event }
            event.flags = step == .selectAll ? .maskCommand : []
            event.setIntegerValueField(.eventSourceUserData, value: tag)
            events.append(event)
        }
        guard !frame.intersects(try other.bounds()), try bounds() == frame,
              AXIsProcessTrusted(), CGPreflightPostEventAccess(), !IsSecureEventInputEnabled()
        else { throw FrontReport.Stop.access }
        let pid = process.processIdentifier
        for event in events {
            guard !IsSecureEventInputEnabled(), process.isRunning, other.process.isRunning,
                  NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
            else { throw FrontReport.Stop.focus }
            event.postToPid(pid)
        }
    }
}

@MainActor final class FrontRun {
    private var peers = [FrontPeer]()
    private var report = FrontReport()
    private var cancelled = false
    private var end = ContinuousClock.now

    func cancel() {
        cancelled = true
        close()
    }

    private func close() {
        for child in peers { child.close() }
        peers = []
    }

    private func wait(_ ms: Int) async throws {
        try await Task.sleep(for: .milliseconds(ms))
        guard !cancelled else { throw FrontReport.Stop.interrupted }
        guard ContinuousClock.now < end else { throw FrontReport.Stop.timeout }
    }

    private func activate(_ target: FrontPeer?, from previous: FrontPeer?) async throws {
        let destination = try target?.app() ?? NSRunningApplication.current
        let origin = try previous?.app() ?? NSRunningApplication.current
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier == origin.processIdentifier
        else { throw FrontReport.Stop.focus }
        if let previous { _ = try await previous.ask(.yieldToController) }
        else { NSApp.yieldActivation(to: destination) }
        if let target { _ = try await target.ask(.activate) }
        else { NSApp.activate() }
        for _ in 0..<40 {
            try await wait(50)
            let current = NSWorkspace.shared.frontmostApplication?.processIdentifier
            if current == destination.processIdentifier {
                if let target {
                    if try await target.ask(.status).ready { return }
                } else if NSApp.isActive { return }
            } else if current != nil && current != origin.processIdentifier { throw FrontReport.Stop.focus }
        }
        throw FrontReport.Stop.focus
    }

    private func group(swift: Bool) async throws {
        defer { close() }
        for second in [false, true] {
            let child = try FrontPeer(swift: swift, second: second)
            peers.append(child)
            _ = try await child.ask(.status)
        }
        try await wait(400)
        for index in 0...1 {
            let target = peers[index], other = peers[1-index]
            report.group(swift: swift, second: index == 1)
            try await activate(target, from: nil)
            try await wait(200)
            for step in FrontStep.allCases {
                let tag = Int64.random(in: 1...Int64.max)
                let watching = try await other.ask(.watch(tag))
                guard watching.quiet else { throw FrontReport.Stop.inactiveWindow }
                let reading = try await target.ask(.prepare(step, tag))
                try target.post(step, tag: tag, reading: reading, other: other)
                try await wait(450)
                let observed = try await target.ask(.read)
                let witness = try await other.ask(.read)
                try report.record(step, target: observed, other: witness)
            }
            try await activate(nil, from: target)
        }
    }

    func run() async -> String {
        end = .now + .seconds(75)
        do {
            try await wait(2000)
            for swift in [false, true] { try await group(swift: swift) }
            return report.summary()
        } catch let reason as FrontReport.Stop { return report.summary(reason) }
        catch { return report.summary(.startup) }
    }
}
