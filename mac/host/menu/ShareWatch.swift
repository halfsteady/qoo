import Foundation
import Synchronization

// One outstanding main-queue ping per sharing interval. Keep main and
// worker breadcrumbs separate so a worker cannot mask a blocked UI call.
final class ShareWatch: Sendable {
    enum Step: String { case idle, screen, signature, capture, rows, attach, ax, icon, open }
    private struct State {
        var sent: TimeInterval?
        var reported = false
        var main = Step.idle
        var catalog = Step.idle
        var scan = Step.idle
    }
    private let state = Mutex(State())
    private let interval: DispatchTimeInterval
    private let warnAfter: TimeInterval
    private let disconnectAfter: TimeInterval
    private let log: @Sendable (String) -> Void

    init(interval: DispatchTimeInterval = .seconds(1), warnAfter: TimeInterval = 2,
         disconnectAfter: TimeInterval = 8, log: @escaping @Sendable (String) -> Void) {
        self.interval = interval
        self.warnAfter = warnAfter
        self.disconnectAfter = disconnectAfter
        self.log = log
    }

    @MainActor func mark(_ step: Step) { state.withLock { $0.main = step } }
    func catalog(_ step: Step) { state.withLock { $0.catalog = step } }
    func scan(_ step: Step) { state.withLock { $0.scan = step } }

    @MainActor func start() -> () -> Void {
        let timer = DispatchSource.makeTimerSource(queue: .global(qos: .userInitiated))
        timer.schedule(deadline: .now(), repeating: interval)
        timer.setEventHandler { @Sendable [weak self] in self?.ping() }
        timer.resume()
        return { timer.cancel() }
    }

    private func ping() {
        let send = state.withLock { state in
            let now = ProcessInfo.processInfo.systemUptime
            if let sent = state.sent {
                if now - sent >= warnAfter && !state.reported {
                    state.reported = true
                    log("main=stalled at=\(state.main.rawValue) seconds=\(Int(now - sent)) " +
                        "catalog=\(state.catalog.rawValue) scan=\(state.scan.rawValue)")
                }
                return false
            }
            state.sent = now
            return true
        }
        if send { DispatchQueue.main.async { [weak self] in self?.answer() } }
    }

    @MainActor private func answer() {
        state.withLock { state in
            if state.reported, let sent = state.sent {
                log("main=recovered seconds=\(Int(ProcessInfo.processInfo.systemUptime - sent))")
            }
            state.sent = nil
            state.reported = false
        }
    }

    var stalled: Bool {
        state.withLock { state in
            guard let sent = state.sent else { return false }
            return ProcessInfo.processInfo.systemUptime - sent >= disconnectAfter
        }
    }
}
