import Foundation

// The address shown to the owner, the browser page, the credential key
// and the WebSocket endpoints must all refer to exactly the same origin.
struct DoorSite: Equatable, Sendable {
    static let addressLimit = 270
    let origin: String
    private let socketBase: String
    var approvalPage: URL { URL(string: origin + "/mac")! }
    func endpoint(pair: Bool) -> URL { URL(string: socketBase + (pair ? "/mac/pair" : "/mac/v1"))! }

    init?(_ address: String) {
        let raw = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard raw.utf8.count <= Self.addressLimit, raw.utf8.allSatisfy({ $0 < 128 }),
              raw.lowercased().hasPrefix("https://") else { return nil }
        var authority = raw.dropFirst(8)
        if authority.last == "/" { authority = authority.dropLast() }
        let parts = authority.split(separator: ":", omittingEmptySubsequences: false)
        guard !parts.isEmpty, parts.count <= 2 else { return nil }
        let host = parts[0].lowercased()
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard host.utf8.count <= 253, labels.count >= 2, labels.last?.first?.isLetter == true,
              labels.allSatisfy({ label in
                  (1...63).contains(label.count) && label.first != "-" && label.last != "-" &&
                  label.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" }
              }) else { return nil }
        var suffix = ""
        if parts.count == 2 {
            guard parts[1].allSatisfy(\.isNumber), let port = UInt16(parts[1]), port > 0 else { return nil }
            if port != 443 { suffix = ":\(port)" }
        }
        origin = "https://" + host + suffix
        socketBase = "wss://" + host + suffix
    }

    #if QOO_DOOR_TRIAL
    private(set) var anchor: Data?
    init(loopback port: UInt16, anchor: Data?) {
        self.anchor = anchor
        origin = (anchor == nil ? "http" : "https") + "://127.0.0.1:\(port)"
        socketBase = (anchor == nil ? "ws" : "wss") + "://127.0.0.1:\(port)"
    }
    #endif
}
