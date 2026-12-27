import AppKit
import ScreenCaptureKit

func diagnostic(_ text: String) {
    try? FileHandle.standardError.write(contentsOf: Data((text + "\n").utf8))
}

// Keep the picker, heartbeat and capture callbacks responsive if the viewer
// stops reading. Queue complete writes in order, with a hard memory bound.
@MainActor final class Output {
    private let fd: Int32
    private let pending: DispatchGroup
    var completed: ((Int32) -> Void)?
    private var closed = false

    init(fd: Int32, pending: DispatchGroup) {
        self.fd = fd
        self.pending = pending
    }

    private struct Pending {
        var bytes: Data
        let picture: UInt32?
        init(_ data: Data) {
            bytes = data
            // Each write is a complete framed message. Keep its identity
            // even after a partial write has consumed the packet header.
            picture = data.withUnsafeBytes { buffer -> UInt32? in
                guard buffer.count >= 12, buffer.loadUnaligned(fromByteOffset: 4, as: UInt16.self).bigEndian == 0x22
                else { return nil }
                return buffer.loadUnaligned(fromByteOffset: 8, as: UInt32.self).bigEndian
            }
        }
    }
    private var queue = [Pending]()
    private var count = 0
    private var writer: DispatchSourceWrite?
    private var status: Int32?
    private var progress = 0.0
    private var partial = false

    func discardPictures() {
        // Never finish sending a partial picture after consent ends. There is
        // no valid boundary for a STATUS in that case, so close the pipe.
        if partial { return abort() }
        queue.removeAll()
        count = 0
    }

    // Return true only when this picture was already partly written.
    // For a normal window close, complete it to preserve the framing.
    @discardableResult
    func discard(window: UInt32?, revoked: Bool) -> Bool {
        let started = partial && queue.first?.picture != nil && (window == nil || queue.first?.picture == window)
        if started && revoked {
            abort()
            return false
        }
        let first = partial ? 1 : 0
        for i in queue.indices.reversed() where i >= first {
            guard let id = queue[i].picture, window == nil || id == window else { continue }
            count -= queue.remove(at: i).bytes.count
        }
        return started
    }

    func write(_ data: Data) throws {
        guard !closed, status == nil, queue.count < 4096, count + data.count <= 68 * 1024 * 1024 else {
            throw VideoError("Viewer stalled")
        }
        queue.append(Pending(data))
        count += data.count
        if writer == nil {
            progress = ProcessInfo.processInfo.systemUptime
            let source = DispatchSource.makeWriteSource(fileDescriptor: fd, queue: .main)
            source.setEventHandler { [weak self] in self?.flush() }
            pending.enter()
            source.setCancelHandler { [pending] in pending.leave() }
            writer = source
            source.resume()
        }
    }

    func flush() {
        while !queue.isEmpty {
            let n = queue[0].bytes.withUnsafeBytes { Darwin.write(fd, $0.baseAddress, $0.count) }
            if n < 0 && errno == EINTR { continue }
            if n < 0 && errno == EAGAIN { return }
            guard n > 0 else { return abort() }
            progress = ProcessInfo.processInfo.systemUptime
            count -= n
            queue[0].bytes.removeFirst(n)
            partial = !queue[0].bytes.isEmpty
            if !partial { queue.removeFirst() }
        }
        writer?.cancel()
        writer = nil
        if let status { close(status) }
    }

    func check() {
        if count > 0 && ProcessInfo.processInfo.systemUptime - progress >= 8 { abort() }
    }

    func finish(_ code: Int32) {
        guard !closed else { return }
        if count == 0 { return close(code) }
        status = code
    }

    func abort() { close(1) }

    private func close(_ code: Int32) {
        guard !closed else { return }
        closed = true
        writer?.cancel()
        writer = nil
        queue.removeAll()
        count = 0
        completed?(code)
    }
}

@MainActor protocol DesktopSession: AnyObject {
    var peer: Connection { get }
    var lastPing: TimeInterval { get }
    func receive(id: UInt32, message: Viewer) throws
    func end(_ reason: String, code: UInt8?) throws
    func restrictSharing(_ state: ScreenState) throws
    func refresh() throws
    func tick() throws
    func shutdown()
}

extension WindowSession: DesktopSession {
    func refresh() throws {}
    func tick() throws {}
    func shutdown() {}
}

@MainActor final class Server: NSObject {
    private let socket: Int32?
    private let output: Output
    func discard(window: UInt32, revoked: Bool) -> Bool {
        output.discard(window: window, revoked: revoked)
    }
    private let picker = Picker()
    enum Event {
        case hello(String), choosing, sharing(String, UInt32), inactive(sleep: Bool)
    }
    var event: ((Event) -> Void)?
    var stopBridgedPictures: (() -> Void)?
    var completed: (Int32) -> Void = { exit($0) }
    private let pending = DispatchGroup()
    private var input: DispatchSourceRead!
    private var clock: DispatchSourceTimer!
    private var session: (any DesktopSession)!
    var makeSession: ((@escaping (Data) throws -> Void) throws -> any DesktopSession)?
    var screen = { ScreenState(CGSessionCopyCurrentDictionary() as? [String: Any]) }
    private var nextRefresh = 0.0
    var greetingDeadline: ContinuousClock.Instant?
    private var capture: WindowCapture?
    private var finished = false

    init(socket: Int32?) {
        self.socket = socket
        output = Output(fd: socket ?? STDOUT_FILENO, pending: pending)
    }

    func start() throws {
        let fd = socket ?? STDOUT_FILENO
        signal(SIGPIPE, SIG_IGN)
        let flags = fcntl(fd, F_GETFL)
        guard flags >= 0, fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0 else {
            throw VideoError("Cannot configure viewer output")
        }
        if let makeSession { session = try makeSession(output.write) }
        else { session = try WindowSession(output: output.write) }
        session.peer.includeHeaderInLimit = stopBridgedPictures != nil
        #if QOO_DOOR_TRIAL
        DoorTests.fixturePeer = session.peer
        DoorTests.fixtureOutput = output
        #endif
        input = DispatchSource.makeReadSource(fileDescriptor: socket ?? STDIN_FILENO, queue: .main)
        pending.enter()
        input.setCancelHandler { [pending] in pending.leave() }
        clock = DispatchSource.makeTimerSource(queue: .main)
        output.completed = { [weak self] code in self?.closed(code) }
        (session as? WindowSession)?.choose = { [weak self] in
            guard let self, self.canShare() else { return }
            self.event?(.choosing)
            #if QOO_DOOR_TRIAL
            guard let session = self.session as? WindowSession else { return self.stop("Missing window") }
            do {
                try DoorTests.selectFixture(session)
                self.event?(.sharing("Fixture", 1))
            } catch { self.stop("Fixture failed") }
            #else
            if self.socket != nil { diagnostic("Choose one window on this Mac, or cancel to disconnect.") }
            self.picker.present()
            #endif
        }
        picker.cancelled = { [weak self] in self?.stop("Window sharing cancelled") }
        picker.selected = { [weak self] filter, window in self?.begin(filter, window) }
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.willSleepNotification] {
            center.addObserver(self, selector: #selector(inactive), name: name, object: nil)
        }
        DistributedNotificationCenter.default().addObserver(
            self, selector: #selector(locked), name: Notification.Name("com.apple.screenIsLocked"),
            object: nil, suspensionBehavior: .deliverImmediately)
        input.setEventHandler { [weak self] in self?.read() }
        input.resume()
        clock.schedule(deadline: .now() + .milliseconds(250), repeating: .milliseconds(250))
        clock.setEventHandler { [weak self] in self?.tick() }
        clock.resume()
    }

    @objc private func inactive(_ notification: Notification) {
        stopSharing(.unknown, sleep: notification.name == NSWorkspace.willSleepNotification)
    }

    // Both the notification and session key are undocumented. Use them
    // only to stop sharing. No notification can start or resume a stream.
    @objc private nonisolated func locked(_ notification: Notification) {
        Task { @MainActor in self.stopSharing(.locked) }
    }

    private func stopPictures() {
        if let stopBridgedPictures {
            // Finish a partial write only inside the private socket. The
            // bridge skips these fragments and can still forward the BYE.
            stopBridgedPictures()
            output.discard(window: nil, revoked: false)
        } else if capture != nil {
            output.discardPictures()
        } else if makeSession != nil {
            output.discard(window: nil, revoked: true)
        }
    }

    func stopSharing(_ state: ScreenState, sleep: Bool = false) {
        guard !finished else { return }
        event?(.inactive(sleep: sleep))
        stopPictures()
        try? session.restrictSharing(state)
        stop()
    }

    private func canShare() -> Bool {
        let state = screen()
        guard state == .available else { stopSharing(state); return false }
        return !finished
    }

    private func begin(_ filter: SCContentFilter, _ window: SCWindow) {
        guard let session = session as? WindowSession, !finished, canShare(), let app = window.owningApplication else { return }
        if let capture {
            if !capture.matches(window) {
                output.discardPictures()
                stop("Selection changed. Reconnect to share a different window.")
            }
            return
        }
        capture = WindowCapture(filter: filter, window: window, session: session) { [weak self] _ in
            self?.stop("Window stream stopped")
        }
        do {
            try session.select(bundle: app.bundleIdentifier, name: app.applicationName,
                               window: WindowInfo(points: window.frame.size, title: window.title ?? app.applicationName))
            if socket != nil && !session.peer.ended {
                event?(.sharing(app.applicationName, window.windowID))
                if event == nil {
                    diagnostic("Sharing one window. Ctrl-C stops sharing.")
                }
            }
        } catch { stop("Cannot publish window") }
    }

    private func read() {
        guard !finished else { return }
        var bytes = [UInt8](repeating: 0, count: 65536)
        let n = Darwin.read(socket ?? STDIN_FILENO, &bytes, bytes.count)
        if n < 0 && (errno == EINTR || errno == EAGAIN) { return }
        if n < 0 { return stop("Viewer read failed") }
        if n == 0 {
            try? session.peer.finish()
            return stop()
        }
        feed(Data(bytes.prefix(n)))
    }

    func feed(_ data: Data) {
        guard !finished else { return }
        if makeSession != nil && !canShare() { return }
        do {
            try session.peer.feed(data) { id, message in
                if case .hello(_, let name, _, _, _, _) = message {
                    if let deadline = greetingDeadline, .now >= deadline { throw VideoError("Viewer timeout") }
                    try session.receive(id: id, message: message)
                    if greetingDeadline != nil {
                        greetingDeadline = nil
                        nextRefresh = ProcessInfo.processInfo.systemUptime + 1
                        output.flush()
                    }
                    if !session.peer.ended { event?(.hello(name)) }
                } else {
                    try session.receive(id: id, message: message)
                }
            }
            if session.peer.ended { stop() }
        } catch { stop("Local session error") }
    }

    private func tick() {
        output.check()
        guard !finished else { return }
        if let deadline = greetingDeadline, .now >= deadline { return stop("Viewer greeting timed out") }
        if (capture != nil || makeSession != nil) && !canShare() { return }
        if session.peer.ended { return stop() }
        if ProcessInfo.processInfo.systemUptime - session.lastPing >= 8 {
            return stop("No viewer heartbeat")
        }
        if makeSession != nil && ProcessInfo.processInfo.systemUptime >= nextRefresh {
            nextRefresh = ProcessInfo.processInfo.systemUptime + 1
            appsChanged()
        }
        do {
            try session.tick()
            try capture?.refresh()
        }
        catch { stop("Window update failed") }
    }

    func appsChanged() {
        guard !finished, makeSession != nil, canShare() else { return }
        do { try session.refresh() }
        catch { stop("Cannot update shared apps") }
    }

    // A reusable desktop host must also handle a blocked viewer on Stop.
    func cancel() {
        if finished { return output.abort() }
        interrupted()
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in self?.output.abort() }
    }

    func interrupted() {
        guard !finished else { return }
        stopPictures()
        try? session.end("Sharing was stopped on the Mac", code: 0)
        stop()
    }

    private func stop(_ error: String = "") {
        guard !finished else { return }
        finished = true
        if !error.isEmpty { diagnostic(error) }
        input.cancel()
        picker.dismiss()
        if !session.peer.ended { try? session.end(error, code: nil) }
        session.peer.disconnect()
        session.shutdown()
        capture?.stop()
        output.finish(error.isEmpty ? 0 : 1)
    }

    private func closed(_ code: Int32) {
        if !finished { stop("Viewer disconnected") }
        clock.cancel()
        NSWorkspace.shared.notificationCenter.removeObserver(self)
        DistributedNotificationCenter.default().removeObserver(self)
        // The owner may close the descriptor as soon as we notify it. Wait
        // for all read/write sources, including prior flushes, to let go.
        pending.notify(queue: .main) { [completed] in completed(code) }
    }
}
