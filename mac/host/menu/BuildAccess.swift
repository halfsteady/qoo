import Foundation
import Security

// One local baseline. No sites, usernames, permission dates or credentials.
// The hash identifies the running code, not its path or marketing version.
struct BuildAccess {
    static let key = "QooBuildAccess"
    private let hash: Data
    private var worked: UInt8 = 0
    private var earlier: UInt8 = 0
    private(set) var needsNotice = false

    static func runningHash() -> Data? {
        var running: SecCode?
        var code: SecStaticCode?
        var info: CFDictionary?
        guard SecCodeCopySelf([], &running) == errSecSuccess, let running,
              SecCodeCopyStaticCode(running, [], &code) == errSecSuccess, let code,
              SecCodeCopySigningInformation(code, [], &info) == errSecSuccess,
              let hash = (info as? [String: Any])?[kSecCodeInfoUnique as String] as? Data,
              !hash.isEmpty else { return nil }
        return hash
    }

    init(hash: Data, previous: Data?) {
        self.hash = hash
        guard let previous, previous.count > 1, let flags = previous.last, flags <= 3 else { return }
        if previous.dropLast() == hash {
            worked = flags
        } else {
            earlier = flags
            needsNotice = true
        }
    }

    mutating func observe(_ report: AccessReport) {
        if report.screen { worked |= 1 }
        if report.control { worked |= 2 }
    }

    func changedSinceSuccess(_ kind: AccessKind) -> Bool {
        let bit: UInt8 = kind == .screen ? 1 : 2
        return earlier & bit != 0 && worked & bit == 0
    }

    // Leave the previous record in place until the first confirmed share.
    // Closing and relaunching before sharing must not consume the reminder.
    var record: Data? { needsNotice ? nil : hash + Data([worked]) }
    mutating func acknowledge() { needsNotice = false }
}
