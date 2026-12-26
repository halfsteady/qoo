import Foundation

// This target is deliberately outside the installed app. No address input,
// browser state, permission checks, persistent credentials or app discovery.
enum DoorFailure: Error, Equatable {
    case handshake(Int), unexpected, closed(Int)
}

private final class Handshake: NSObject, URLSessionWebSocketDelegate {
    let opened = AsyncThrowingStream<Void, Error>.makeStream()

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, webSocketTask task: URLSessionWebSocketTask,
                    didOpenWithProtocol selected: String?) {
        guard selected == DoorLink.name, let response = task.response as? HTTPURLResponse,
              response.statusCode == 101, response.value(forHTTPHeaderField: "Sec-WebSocket-Extensions") == nil
        else {
            opened.continuation.finish(throwing: DoorFailure.unexpected)
            task.cancel()
            return
        }
        opened.continuation.yield(())
        opened.continuation.finish()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let status = (task.response as? HTTPURLResponse)?.statusCode ?? 0
        opened.continuation.finish(throwing: DoorFailure.handshake(status))
    }
}

private func hex(_ text: String, count: Int) -> Bool {
    text.utf8.count == count && text.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
}

struct PairOffer: Decodable {
    let id, code: String
    var valid: Bool {
        hex(id, count: 24) && code.utf8.count == 6 && code.utf8.allSatisfy { (48...57).contains($0) }
    }
}

struct TrialPair {
    let id: String
    fileprivate let credential: String
    fileprivate let port: UInt16

    private struct Approval: Decodable { let id, credential: String }

    fileprivate init(link: DoorLink, offer: PairOffer) async throws {
        let reply = try await link.text(Approval.self)
        guard offer.valid, reply.id == offer.id, hex(reply.credential, count: 64) else {
            throw DoorFailure.unexpected
        }
        id = offer.id
        credential = reply.credential
        port = link.port
    }
}

final class DoorLink: Sendable {
    static let name = "qoo-mac-v1"
    private static let limit = 65_536
    private let session: URLSession
    private let web: URLSessionWebSocketTask
    fileprivate let port: UInt16

    private init(port: UInt16, path: String, fields: [String: String]) async throws {
        let delegate = Handshake()
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.connectionProxyDictionary = [:]
        config.urlCache = nil
        config.timeoutIntervalForRequest = 130
        let url = URL(string: "ws://127.0.0.1:\(port)/mac/\(path)")!
        var request = URLRequest(url: url)
        request.setValue(Self.name, forHTTPHeaderField: "Sec-WebSocket-Protocol")
        for (key, value) in fields { request.setValue(value, forHTTPHeaderField: key) }
        self.port = port
        session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        web = session.webSocketTask(with: request)
        web.maximumMessageSize = Self.limit
        web.resume()
        let timer = deadline(10)
        defer { timer.cancel() }
        do {
            for try await _ in delegate.opened.stream { return }
            throw DoorFailure.unexpected
        } catch {
            close()
            throw error
        }
    }

    private func deadline(_ seconds: Int) -> Task<Void, Never> {
        Task { [web] in
            do { try await Task.sleep(for: .seconds(seconds)) } catch { return }
            if !Task.isCancelled { web.cancel() }
        }
    }

    func close() {
        web.cancel(with: .normalClosure, reason: nil)
        session.invalidateAndCancel()
    }

    private func receive() async throws -> URLSessionWebSocketTask.Message {
        do { return try await web.receive() }
        catch { throw DoorFailure.closed(web.closeCode.rawValue) }
    }

    fileprivate func text<T: Decodable>(_ type: T.Type) async throws -> T {
        guard case .string(let data) = try await receive(), data.utf8.count <= 1024 else {
            throw DoorFailure.unexpected
        }
        return try JSONDecoder().decode(type, from: Data(data.utf8))
    }

    static func pair(port: UInt16, display: @Sendable (PairOffer) -> Void) async throws -> TrialPair {
        let name = Data("Disposable Mac".utf8).base64EncodedString()
        let link = try await DoorLink(port: port, path: "pair", fields: ["Qoo-Mac-Name": name])
        defer { link.close() }
        let timer = link.deadline(120)
        defer { timer.cancel() }
        let offer = try await link.text(PairOffer.self)
        guard offer.valid else { throw DoorFailure.unexpected }
        display(offer)
        return try await TrialPair(link: link, offer: offer)
    }

    static func connect(_ pair: TrialPair) async throws -> DoorLink {
        try await DoorLink(port: pair.port, path: "v1", fields: [
            "Qoo-Mac-ID": pair.id, "Authorization": "Bearer " + pair.credential
        ])
    }

    // One outstanding read and one awaited write. Neither direction
    // assumes that WebSocket messages end on QMAC record boundaries.
    func read() async throws -> Data {
        guard case .data(let bytes) = try await receive(), !bytes.isEmpty else { throw DoorFailure.unexpected }
        return bytes
    }

    func write(_ data: Data) async throws {
        var rest = data
        while !rest.isEmpty {
            let chunk = rest.prefix(Self.limit)
            let timer = deadline(20)
            defer { timer.cancel() }
            try await web.send(.data(chunk))
            rest.removeFirst(chunk.count)
        }
    }
}
