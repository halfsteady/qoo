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

    // Only used to choose the wording of the update hint. Match Apple's
    // Developer ID Application requirement (TN3127), not a team name.
    static let developerID: Bool = {
        var code: SecCode?
        var rule: SecRequirement?
        let requirement = "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
            + " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
        guard SecCodeCopySelf([], &code) == errSecSuccess, let code,
              SecRequirementCreateWithString(requirement as CFString, [], &rule) == errSecSuccess, let rule
        else { return false }
        return SecCodeCheckValidity(code, [], rule) == errSecSuccess
    }()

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
        // Bits 0–1 are successes in the recorded build. Bits 2–3 carry
        // earlier successes still missing there. Older records use only 0–1.
        guard let previous, previous.count > 1, let flags = previous.last, flags <= 0x0f else { return }
        let current = flags & 3
        let pending = flags >> 2
        if previous.dropLast() == hash {
            worked = current
            earlier = pending & ~current
        } else {
            earlier = current | pending
            needsNotice = true
        }
    }

    mutating func observe(_ report: AccessReport) {
        if report.screen { worked |= 1 }
        if report.control { worked |= 2 }
        earlier &= ~worked
    }

    func changedSinceSuccess(_ kind: AccessKind) -> Bool {
        let bit: UInt8 = kind == .screen ? 1 : 2
        return earlier & bit != 0
    }

    // Leave the previous record in place until the first confirmed share.
    // Closing and relaunching before sharing must not consume the reminder.
    var record: Data? { needsNotice ? nil : hash + Data([worked | (earlier << 2)]) }
    mutating func acknowledge() { needsNotice = false }
}
