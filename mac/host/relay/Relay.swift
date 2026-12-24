import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

// Each direction can have one outstanding read. A stalled viewer cannot
// grow the relay or block the reverse path (heartbeats, credit and BYE).
private struct Buffer {
    private var bytes = [UInt8](repeating: 0, count: 65536)
    private var offset = 0
    private var end = 0
    // EOF may be hidden behind a full buffer, with no further poll events.
    private(set) var expires = Double.infinity
    var empty: Bool { offset == end }

    mutating func fill(_ fd: Int32) throws -> Bool {
        let n = read(fd, &bytes, bytes.count)
        if n < 0 && (errno == EAGAIN || errno == EINTR) { return true }
        // Linux may report a reset after the last BYE when the desktop
        // closes with unread viewer input. Already-read bytes still drain.
        if n < 0 && errno == ECONNRESET { return false }
        guard n >= 0 else { throw LocalError("Read failed") }
        offset = 0
        end = n
        if n > 0 { expires = ProcessInfo.processInfo.systemUptime + 8 }
        return n > 0
    }

    mutating func flush(_ fd: Int32) -> Bool {
        let n = bytes.withUnsafeBytes { write(fd, $0.baseAddress! + offset, end - offset) }
        if n < 0 && (errno == EAGAIN || errno == EINTR) { return true }
        guard n > 0 else { return false }
        offset += n
        expires = empty ? .infinity : ProcessInfo.processInfo.systemUptime + 8
        return true
    }
}

private func forward(_ socket: Int32) throws {
    for fd in [STDIN_FILENO, STDOUT_FILENO, socket] {
        let flags = fcntl(fd, F_GETFL)
        guard flags >= 0, fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0 else {
            throw LocalError("Cannot configure relay")
        }
    }
    var request = Buffer(), reply = Buffer()
    var inputOpen = true, reading = true, writing = true
    var drain = Double.infinity
    while true {
        if !inputOpen && writing && request.empty {
            _ = shutdown(socket, Int32(SHUT_WR))
            writing = false
        }
        if !reading && reply.empty && !writing { return }
        // After either EOF, allow a final response but never wait for
        // another viewer command or a permanently blocked output pipe.
        let now = ProcessInfo.processInfo.systemUptime
        if !inputOpen && drain.isInfinite { drain = now + 2 }
        let deadline = min(drain, reply.expires, writing ? request.expires : .infinity)
        if now >= deadline { throw LocalError("Relay timed out") }
        let timeout = deadline.isInfinite ? -1 : Int32(ceil((deadline - now) * 1000))
        let receive = reading && reply.empty
        let send = writing && !request.empty
        var fds = [
            pollfd(fd: inputOpen && request.empty ? STDIN_FILENO : -1, events: Int16(POLLIN), revents: 0),
            pollfd(fd: STDOUT_FILENO, events: reply.empty ? 0 : Int16(POLLOUT), revents: 0),
            pollfd(fd: receive || send ? socket : -1,
                   events: (receive ? Int16(POLLIN) : 0) | (send ? Int16(POLLOUT) : 0), revents: 0)
        ]
        let result = poll(&fds, 3, timeout)
        if result < 0 && errno == EINTR { continue }
        guard result >= 0 else { throw LocalError("Relay poll failed") }
        if fds[1].revents != 0 {
            guard !reply.empty, reply.flush(STDOUT_FILENO) else { throw LocalError("Viewer disconnected") }
        }
        if fds[0].revents != 0 { inputOpen = try request.fill(STDIN_FILENO) }
        if fds[2].revents != 0 {
            if receive, try !reply.fill(socket) {
                reading = false
                inputOpen = false
            }
            // A closed socket may still hold a complete BYE to read.
            if send && !request.flush(socket) {
                inputOpen = false
                writing = false
            }
        }
    }
}

// The viewer retries exit 1 on first contact. Other errors need attention.
func relayFailureStatus(_ error: Error) -> Int32 {
    (error as? LocalError)?.noSession == true ? 1 : 2
}

func runRelay(folder: String? = nil) throws {
    signal(SIGPIPE, SIG_IGN)
    guard isatty(STDIN_FILENO) == 0, isatty(STDOUT_FILENO) == 0 else {
        throw LocalError("Use binary pipes for --stdio")
    }
    let fd: Int32
    do {
        fd = try Local(folder: folder).connectViewer()
    } catch {
        let reason = (error as? LocalError)?.viewerMessage
            ?? "Start qoo-mac-share in Terminal or use Qoo Mac Host on the Mac, then reconnect."
        let output = FileHandle.standardOutput
        try output.write(contentsOf: Host.hello("qoo-mac/1").packet().framed())
        try output.write(contentsOf: Host.bye(3, reason).packet().framed())
        throw error
    }
    defer { close(fd) }
    try forward(fd)
}
