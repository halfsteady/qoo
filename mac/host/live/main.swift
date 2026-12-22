import AppKit
import ScreenCaptureKit

func diagnostic(_ text: String) {
    try? FileHandle.standardError.write(contentsOf: Data((text + "\n").utf8))
}

// Keep the picker, heartbeat and capture callbacks responsive if the viewer
// stops reading. Queue complete writes in order, with a hard memory bound.
@MainActor final class Output {
    private var queue = [Data]()
    private var count = 0
    private var writer: DispatchSourceWrite?
    private var status: Int32?
    private var progress = 0.0
    private var partial = false

    func discardOnLock() {
        // Never finish sending a partial picture after a lock. There is
        // no valid boundary for a STATUS in that case, so close the pipe.
        if partial { exit(1) }
        queue.removeAll()
        count = 0
    }

    func write(_ data: Data) throws {
        guard queue.count < 4096, count + data.count <= 68 * 1024 * 1024 else {
            throw VideoError("Viewer stalled")
        }
        queue.append(data)
        count += data.count
        if writer == nil {
            progress = ProcessInfo.processInfo.systemUptime
            let source = DispatchSource.makeWriteSource(fileDescriptor: STDOUT_FILENO, queue: .main)
            source.setEventHandler { [weak self] in self?.flush() }
            writer = source
            source.resume()
        }
    }

    private func flush() {
        while !queue.isEmpty {
            let n = queue[0].withUnsafeBytes { Darwin.write(STDOUT_FILENO, $0.baseAddress, $0.count) }
            if n < 0 && errno == EINTR { continue }
            if n < 0 && errno == EAGAIN { return }
            guard n > 0 else { exit(1) }
            progress = ProcessInfo.processInfo.systemUptime
            count -= n
            queue[0].removeFirst(n)
            partial = !queue[0].isEmpty
            if !partial { queue.removeFirst() }
        }
        writer?.cancel()
        writer = nil
        if let status { exit(status) }
    }

    func check() {
        if count > 0 && ProcessInfo.processInfo.systemUptime - progress >= 8 { exit(1) }
    }

    func finish(_ code: Int32) {
        if count == 0 { exit(code) }
        status = code
    }
}

@MainActor final class Server: NSObject {
    private let output = Output()
    private let picker = Picker()
    private let input = DispatchSource.makeReadSource(fileDescriptor: STDIN_FILENO, queue: .main)
    private let clock = DispatchSource.makeTimerSource(queue: .main)
    private var session: WindowSession!
    private var capture: WindowCapture?
    private var finished = false

    func start() throws {
        signal(SIGPIPE, SIG_IGN)
        let flags = fcntl(STDOUT_FILENO, F_GETFL)
        guard flags >= 0, fcntl(STDOUT_FILENO, F_SETFL, flags | O_NONBLOCK) == 0 else {
            throw VideoError("Cannot configure stdout")
        }
        session = try WindowSession(output: output.write)
        session.choose = { [weak self] in
            guard let self, self.canShare() else { return }
            self.picker.present()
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

    @objc private func inactive(_ notification: Notification) { stop("Mac session became inactive") }

    // Both the notification and session key are undocumented. Use them
    // only to stop sharing. No notification can start or resume a stream.
    @objc private nonisolated func locked(_ notification: Notification) {
        Task { @MainActor in self.stopSharing(.locked) }
    }

    private func stopSharing(_ state: ScreenState) {
        guard !finished else { return }
        if capture != nil { output.discardOnLock() }
        try? session.restrictSharing(state)
        stop()
    }

    private func canShare() -> Bool {
        let state = ScreenState(CGSessionCopyCurrentDictionary() as? [String: Any])
        guard state == .available else { stopSharing(state); return false }
        return !finished
    }

    private func begin(_ filter: SCContentFilter, _ window: SCWindow) {
        guard !finished, canShare(), let app = window.owningApplication else { return }
        if let capture {
            if !capture.matches(window) {
                output.discardOnLock()
                stop("Selection changed. Reconnect to share a different window.")
            }
            return
        }
        capture = WindowCapture(filter: filter, window: window, session: session) { [weak self] error in
            diagnostic("Window stream failed: \(error)")
            self?.stop("Window stream stopped")
        }
        do {
            try session.select(bundle: app.bundleIdentifier, name: app.applicationName,
                               window: WindowInfo(points: window.frame.size, title: window.title ?? app.applicationName))
        } catch { stop("Cannot publish window") }
    }

    private func read() {
        guard !finished else { return }
        var bytes = [UInt8](repeating: 0, count: 65536)
        let n = Darwin.read(STDIN_FILENO, &bytes, bytes.count)
        if n < 0 && (errno == EINTR || errno == EAGAIN) { return }
        do {
            if n == 0 { try session.peer.finish() }
            else if n > 0 {
                try session.peer.feed(Data(bytes.prefix(n)), receive: session.receive)
            } else { return stop("Viewer read failed") }
            if session.peer.ended { stop() }
        } catch { stop("Local session error") }
    }

    private func tick() {
        output.check()
        guard !finished else { return }
        if capture != nil && !canShare() { return }
        if session.peer.ended { return stop() }
        if ProcessInfo.processInfo.systemUptime - session.lastPing >= 8 {
            return stop("No viewer heartbeat")
        }
        do { try capture?.refresh() }
        catch { stop("Window update failed") }
    }

    private func stop(_ error: String = "") {
        guard !finished else { return }
        finished = true
        input.cancel()
        SCContentSharingPicker.shared.remove(picker)
        SCContentSharingPicker.shared.isActive = false
        if !session.peer.ended { try? session.end(error) }
        capture?.stop()
        output.finish(error.isEmpty ? 0 : 1)
    }
}

let arguments = Array(CommandLine.arguments.dropFirst())
switch arguments {
case ["--stdio"]:
    guard #available(macOS 15.2, *) else { diagnostic("The window picker requires macOS 15.2"); exit(1) }
    guard isatty(STDIN_FILENO) == 0, isatty(STDOUT_FILENO) == 0 else {
        diagnostic("Use binary pipes for --stdio")
        exit(1)
    }
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let server = Server()
    do { try server.start() } catch { diagnostic(String(describing: error)); exit(1) }
    withExtendedLifetime(server) { app.run() }
case ["--list"]:
    Task { @MainActor in
        do { try await listWindows(); exit(0) }
        catch { diagnostic(String(describing: error)); exit(1) }
    }
    RunLoop.main.run()
default:
    diagnostic("usage: qoo-mac-host --stdio | --list")
    exit(2)
}
