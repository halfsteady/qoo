import Foundation

// A private socket pair adapts the WebSocket to the same stream used by
// Server and ViewerStart. No listener path is published. One bounded chunk
// in each direction, with back pressure all the way to the other writer.
enum DoorPipe {
    private static func runServer(_ host: Int32,
                                  serve: @escaping @Sendable (Int32) throws -> ViewerStart.Failure?) async throws -> ViewerStart.Failure? {
        try await withCheckedThrowingContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                let result = Result { try serve(host) }
                // The last dispatch source has retired. Let the outbound
                // reader drain any final BYE before closing the WebSocket.
                shutdown(host, SHUT_RDWR)
                done.resume(with: result)
            }
        }
    }

    static func run(_ link: DoorLink, first: Data,
                    serve: @escaping @Sendable (Int32) throws -> ViewerStart.Failure?) async throws -> ViewerStart.Failure? {
        var sockets = [Int32](repeating: -1, count: 2)
        guard socketpair(AF_UNIX, SOCK_STREAM, 0, &sockets) == 0 else { throw DoorFailure.unexpected }
        let host = sockets[0], bridge = sockets[1]
        defer {
            close(bridge)
            close(host)
        }
        var on: Int32 = 1
        for fd in sockets {
            guard setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout.size(ofValue: on))) == 0,
                  fcntl(fd, F_SETFD, FD_CLOEXEC) == 0 else { throw DoorFailure.unexpected }
        }

        try Task.checkCancellation()
        async let server = runServer(host, serve: serve)
        let result = await withTaskCancellationHandler {
            await withTaskGroup(of: DoorFailure?.self) { group in
                group.addTask {
                    do {
                        var bytes = first
                        while !Task.isCancelled {
                            guard await write(bytes, to: bridge) else { return nil }
                            bytes = try await link.read()
                        }
                        return nil
                    } catch let error as DoorFailure { return error }
                    catch { return .closed(link.closeCode) }
                }
                group.addTask {
                    do {
                        while !Task.isCancelled, let bytes = await read(bridge) {
                            try await link.write(bytes)
                        }
                        return nil
                    } catch { return .closed(link.closeCode) }
                }
                let reason = await group.next() ?? nil
                // A concurrent send can fail as the close frame arrives.
                // Preserve terminal codes from the door in either direction.
                let code = link.closeCode
                group.cancelAll()
                shutdown(bridge, SHUT_RDWR)
                link.close()
                return code == 4001 || code == 4002 ? DoorFailure.closed(code) : reason
            }
        } onCancel: {
            shutdown(bridge, SHUT_RDWR)
            link.close()
        }
        // Never reuse either descriptor under a pending dispatch source.
        let failure = try await server
        if let result { throw result }
        return failure
    }

    // Blocking socket calls run outside the cooperative Swift executor.
    private static func read(_ fd: Int32) async -> Data? {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                var buffer = [UInt8](repeating: 0, count: 65_536)
                var n: Int
                repeat { n = Darwin.read(fd, &buffer, buffer.count) } while n < 0 && errno == EINTR
                done.resume(returning: n > 0 ? Data(buffer.prefix(n)) : nil)
            }
        }
    }

    private static func write(_ bytes: Data, to fd: Int32) async -> Bool {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                let ok = bytes.withUnsafeBytes { buffer in
                    var sent = 0
                    while sent < buffer.count {
                        let n = Darwin.write(fd, buffer.baseAddress! + sent, buffer.count - sent)
                        if n < 0 && errno == EINTR { continue }
                        guard n > 0 else { return false }
                        sent += n
                    }
                    return true
                }
                done.resume(returning: ok)
            }
        }
    }
}

enum DoorEnd: Equatable {
    case finished, removed, retry, limited, refused, replaced, invalid

    init(_ error: Error) {
        switch error {
        case DoorFailure.closed(1000): self = .finished
        case DoorFailure.closed(4001): self = .removed
        case DoorFailure.handshake(403): self = .refused
        case DoorFailure.closed(4002): self = .replaced
        case DoorFailure.handshake(429): self = .limited
        // Older doors can still be waiting for a stale connection to expire.
        case DoorFailure.handshake(0), DoorFailure.handshake(409), DoorFailure.handshake(503),
             DoorFailure.closed(0), DoorFailure.closed(1001), DoorFailure.closed(1006),
             DoorFailure.closed(1011), DoorFailure.closed(1012), DoorFailure.closed(1013): self = .retry
        default: self = .invalid
        }
    }

    func delay(attempt: Int) -> Duration {
        if self == .limited { return .seconds(Double.random(in: 60...65)) }
        let ceiling = min(30.0, 1.5 * Double(1 << min(attempt, 5)))
        return .seconds(Double.random(in: max(1, ceiling / 2)...ceiling))
    }
}
