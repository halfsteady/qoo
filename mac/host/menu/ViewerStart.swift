import Foundation
import Synchronization

// The listener owns the descriptor until the main actor claims it. While
// the catalog is checked, keep draining a bounded prefix so a viewer's
// queued HELLO and PING cannot hide EOF. Only the server parses messages.
final class ViewerStart: Sendable {
    enum Failure: String {
        case expired = "The Mac did not finish checking its shared apps. Try again."
        case unavailable = "The Mac cannot check its apps. Quit Qoo Mac Host there and open it again."
    }
    enum Result { case claimed, disconnected, failed(Failure), cancelled, stopped }
    private struct State {
        var result: Result?
        var prefix = Data()
    }
    private let state = Mutex(State())
    private let answered = Mutex(false)
    private let wake = DispatchSemaphore(value: 0)
    let deadline: ContinuousClock.Instant

    init(timeout: Duration) { deadline = .now + timeout }

    // A single small nonblocking write on a fresh local socket. A short
    // write retires this connection rather than repeating a partial HELLO.
    func greet(_ fd: Int32) throws -> Bool {
        var on: Int32 = 1
        guard setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout.size(ofValue: on))) == 0
        else { return false }
        let hello = try Host.hello("qoo-mac/1").packet().framed()
        return hello.withUnsafeBytes { send(fd, $0.baseAddress, $0.count, MSG_DONTWAIT) == $0.count }
    }

    var buffered: Int { state.withLock { $0.prefix.count } }

    // Only the listener writes before claim. A stalled or gone peer
    // must never hold the account lock while we explain a failed start.
    func refuse(_ fd: Int32, _ failure: Failure) {
        Self.sendLast(fd, .bye(3, failure.rawValue))
    }

    static func sendLast(_ fd: Int32, _ message: Host) {
        guard let data = try? message.packet().framed() else { return }
        _ = data.withUnsafeBytes { send(fd, $0.baseAddress, $0.count, MSG_DONTWAIT) }
    }

    func markAnswered() { answered.withLock { $0 = true } }

    // Keep an independent socket deadline even after the main actor
    // claims the descriptor. Never close or reuse it under a live source.
    func awaitServer(_ fd: Int32, done: DispatchSemaphore, watch: ShareWatch?) -> Bool {
        while !answered.withLock({ $0 }) {
            if ContinuousClock.now >= deadline {
                shutdown(fd, SHUT_RDWR)
                done.wait()
                return true
            }
            if done.wait(timeout: .now() + .milliseconds(50)) == .success { return false }
        }
        if let watch {
            while done.wait(timeout: .now() + .milliseconds(250)) == .timedOut {
                if watch.stalled {
                    shutdown(fd, SHUT_RDWR)
                    done.wait()
                    break
                }
            }
        } else { done.wait() }
        return false
    }

    func cancel(_ failure: Failure? = nil, stopped: Bool = false) {
        state.withLock {
            if $0.result == nil { $0.result = failure.map(Result.failed) ?? (stopped ? .stopped : .cancelled) }
        }
        wake.signal()
    }

    func claim() -> Data? {
        defer { wake.signal() }
        return state.withLock {
            guard $0.result == nil, ContinuousClock.now < deadline else { return nil }
            $0.result = .claimed
            let prefix = $0.prefix
            $0.prefix = Data()
            return prefix
        }
    }

    func wait(_ fd: Int32) -> Result {
        var bytes = [UInt8](repeating: 0, count: 16384)
        while true {
            let result = state.withLock { state -> Result? in
                if let result = state.result { return result }
                if ContinuousClock.now >= deadline {
                    state.result = .failed(.expired)
                } else {
                    let n = recv(fd, &bytes, bytes.count, MSG_DONTWAIT)
                    if n > 0 && state.prefix.count + n <= 128 * 1024 {
                        state.prefix.append(contentsOf: bytes.prefix(n))
                    } else if n >= 0 || (errno != EAGAIN && errno != EINTR) {
                        state.result = .disconnected
                    }
                }
                return state.result
            }
            if let result { return result }
            _ = wake.wait(timeout: .now() + .milliseconds(20))
        }
    }
}
