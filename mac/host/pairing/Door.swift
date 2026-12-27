import Foundation
import Synchronization

enum DoorFailure: Error, Equatable {
    case handshake(Int), unexpected, closed(Int)
}

private final class Handshake: NSObject, URLSessionWebSocketDelegate {
    private let site: DoorSite

    init(site: DoorSite) { self.site = site }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust else {
            return completionHandler(.cancelAuthenticationChallenge, nil)
        }
        #if QOO_DOOR_TRIAL
        if let anchor = site.anchor {
            return TrialTrust.evaluate(challenge, anchor: anchor, completion: completionHandler)
        }
        #endif
        completionHandler(.performDefaultHandling, nil)
    }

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

// Only the identity of mac/host and its commit date cross the connection.
// A peer can announce a version, never a download destination.
struct HostSource: Equatable, Sendable {
    static let field = "Qoo-Mac-App"
    let tree: String
    let time: UInt64
    var header: String { "\(tree) \(time)" }

    init?(_ header: String) {
        guard (42...53).contains(header.utf8.count) else { return nil }
        let bytes = Array(header.utf8)
        let digits = bytes.dropFirst(41)
        guard bytes[40] == 32, digits.allSatisfy({ (48...57).contains($0) }),
              bytes.prefix(40).allSatisfy({ (48...57).contains($0) || (65...70).contains($0) || (97...102).contains($0) }),
              let value = UInt64(String(decoding: digits, as: UTF8.self)) else { return nil }
        tree = String(decoding: bytes.prefix(40), as: UTF8.self).lowercased()
        time = value
    }

    init?(info: [String: Any]?) {
        guard let tree = info?["QooSource"] as? String, let time = info?["QooSourceTime"] as? NSNumber,
              CFGetTypeID(time) != CFBooleanGetTypeID() else { return nil }
        self.init(tree + " " + time.stringValue)
    }

    func isNewer(than local: HostSource?) -> Bool {
        guard let local else { return false }
        return tree != local.tree && time > local.time
    }
}

struct PairOffer: Decodable {
    let id, code: String
    var valid: Bool {
        hex(id, count: 24) && code.utf8.count == 6 && code.utf8.allSatisfy { (48...57).contains($0) }
    }
}

struct DevicePair: Sendable {
    let id: String
    let credential: String
    let site: DoorSite

    private struct Approval: Decodable { let id, credential: String }

    init(site: DoorSite, id: String, credential: String) throws {
        guard hex(id, count: 24), hex(credential, count: 64) else { throw DoorFailure.unexpected }
        self.site = site
        self.id = id
        self.credential = credential
    }

    fileprivate init(link: DoorLink, offer: PairOffer) async throws {
        let reply = try await link.text(Approval.self)
        guard offer.valid, reply.id == offer.id else { throw DoorFailure.unexpected }
        try self.init(site: link.site, id: offer.id, credential: reply.credential)
    }
}

final class DoorLink: Sendable {
    static let name = "qoo-mac-v1"
    private static let limit = 65_536
    private let session: URLSession
    private let web: URLSessionWebSocketTask
    fileprivate let site: DoorSite

    private init(site: DoorSite, pairing: Bool, fields: [String: String]) async throws {
        let delegate = Handshake(site: site)
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        #if QOO_DOOR_TRIAL
        config.connectionProxyDictionary = [:]
        #endif
        config.urlCache = nil
        config.timeoutIntervalForRequest = 130
        let url = site.endpoint(pair: pairing)
        var request = URLRequest(url: url)
        request.setValue(Self.name, forHTTPHeaderField: "Sec-WebSocket-Protocol")
        for (key, value) in fields { request.setValue(value, forHTTPHeaderField: key) }
        self.site = site
        session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        web = session.webSocketTask(with: request)
        web.maximumMessageSize = Self.limit
        web.resume()
        let timer = deadline(10)
        defer { timer.cancel() }
        do {
            try await withTaskCancellationHandler {
                for try await _ in delegate.opened.stream { return }
                throw DoorFailure.unexpected
            } onCancel: { [web] in web.cancel() }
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

    private let closing = Mutex(false)
    private let stopped = Mutex(false)

    func stopPictures() { stopped.withLock { $0 = true } }

    func close() {
        let first = closing.withLock { closed in
            defer { closed = true }
            return !closed
        }
        guard first else { return }
        web.cancel(with: .normalClosure, reason: nil)
        session.finishTasksAndInvalidate()
    }

    func abort() {
        web.cancel()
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

    static func deviceName(_ name: String) -> String? {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (1...64).contains(trimmed.unicodeScalars.count),
              trimmed.unicodeScalars.allSatisfy({ scalar in
                  switch scalar.properties.generalCategory {
                  case .control, .format, .surrogate, .privateUse, .unassigned,
                       .lineSeparator, .paragraphSeparator: return false
                  case .spaceSeparator: return scalar == " "
                  default: return true
                  }
              }) else { return nil }
        return trimmed
    }

    static func pair(site: DoorSite, name: String,
                     display: @escaping @Sendable (PairOffer) async -> Void) async throws -> DevicePair {
        guard let trimmed = deviceName(name) else { throw DoorFailure.unexpected }
        let link = try await DoorLink(site: site, pairing: true,
                                      fields: ["Qoo-Mac-Name": Data(trimmed.utf8).base64EncodedString()])
        defer { link.close() }
        return try await withTaskCancellationHandler {
            let timer = link.deadline(120)
            defer { timer.cancel() }
            let offer = try await link.text(PairOffer.self)
            guard offer.valid else { throw DoorFailure.unexpected }
            try Task.checkCancellation()
            await display(offer)
            try Task.checkCancellation()
            return try await DevicePair(link: link, offer: offer)
        } onCancel: { link.close() }
    }

    var closeCode: Int { web.closeCode.rawValue }

    static func connect(_ pair: DevicePair, source: HostSource? = nil) async throws -> DoorLink {
        var fields = ["Qoo-Mac-ID": pair.id, "Authorization": "Bearer " + pair.credential]
        fields[HostSource.field] = source?.header
        return try await DoorLink(site: pair.site, pairing: false, fields: fields)
    }

    var offeredSource: HostSource? {
        guard let response = web.response as? HTTPURLResponse, response.statusCode == 101,
              let field = response.value(forHTTPHeaderField: HostSource.field) else { return nil }
        return HostSource(field)
    }

    // One outstanding read and one awaited write. Neither direction
    // assumes that WebSocket messages end on QMAC record boundaries.
    func read() async throws -> Data {
        guard case .data(let bytes) = try await receive(), !bytes.isEmpty else { throw DoorFailure.unexpected }
        return bytes
    }

    func write(_ data: Data, picture: Bool = false) async throws {
        if picture && stopped.withLock({ $0 }) { return }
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
