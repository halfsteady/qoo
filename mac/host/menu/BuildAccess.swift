import CryptoKit
import Foundation
import Security

// One local baseline. No sites, usernames, permission dates or credentials.
// The hash identifies the running code, not its path or marketing version.
struct BuildAccess {
    static let key = "QooBuildAccess"
    private let hash: Data
    private let signer: Signer?
    private var worked: UInt8 = 0
    private var earlier: UInt8 = 0
    private(set) var needsNotice = false

    // A local comparison for the reminder only. Never persist a team ID.
    struct Signer {
        fileprivate let digest: Data

        init?(identifier: String?, team: String?) {
            guard let identifier, !identifier.isEmpty, !identifier.utf8.contains(0),
                  let team, !team.isEmpty, !team.utf8.contains(0) else { return nil }
            digest = Data(SHA256.hash(data: Data((identifier + "\0" + team).utf8)))
        }
    }

    static var developerID: Bool { running?.signer != nil }

    static let running: (hash: Data, signer: Signer?)? = {
        var running: SecCode?
        var code: SecStaticCode?
        var info: CFDictionary?
        guard SecCodeCopySelf([], &running) == errSecSuccess, let running,
              SecCodeCopyStaticCode(running, [], &code) == errSecSuccess, let code,
              SecCodeCopySigningInformation(code, [], &info) == errSecSuccess,
              let hash = (info as? [String: Any])?[kSecCodeInfoUnique as String] as? Data,
              !hash.isEmpty else { return nil }

        // Match Apple's Developer ID Application requirement (TN3127).
        // Keep tracking build changes even if validation or team lookup fails.
        var rule: SecRequirement?
        let requirement = "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
            + " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
        let flags = SecCSFlags(rawValue: kSecCSSigningInformation)
        guard SecRequirementCreateWithString(requirement as CFString, [], &rule) == errSecSuccess, let rule,
              SecCodeCheckValidity(running, [], rule) == errSecSuccess,
              SecCodeCopySigningInformation(code, flags, &info) == errSecSuccess,
              let details = info as? [String: Any] else { return (hash, nil) }
        return (hash, Signer(identifier: details[kSecCodeInfoIdentifier as String] as? String,
                             team: details[kSecCodeInfoTeamIdentifier as String] as? String))
    }()

    // Records are hash, optional signer digest (bit 7), then flags.
    // Bits 0–1 are successes in that build. Bits 2–3 carry earlier
    // successes still missing there. Legacy records have no signer.
    private static let hasSigner: UInt8 = 0x80

    init(hash: Data, signer: Signer? = nil, previous: Data?) {
        self.hash = hash
        self.signer = signer
        guard let previous, previous.count > 1, let flags = previous.last, flags & 0x70 == 0 else { return }
        let current = flags & 3
        let pending = (flags >> 2) & 3
        var previousHash = previous.dropLast()
        var sameSigner = false
        if flags & Self.hasSigner != 0, previousHash.count > SHA256.byteCount {
            let digest = previousHash.suffix(SHA256.byteCount)
            previousHash = previousHash.dropLast(SHA256.byteCount)
            sameSigner = signer?.digest == digest
        }
        if previousHash == hash {
            worked = current
            earlier = pending & ~current
        } else {
            earlier = current | pending
            needsNotice = !sameSigner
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

    // Cancelling a reminder must leave it pending across restarts.
    var record: Data? {
        guard !needsNotice else { return nil }
        let flags = worked | (earlier << 2)
        guard let signer else { return hash + Data([flags]) }
        return hash + signer.digest + Data([flags | Self.hasSigner])
    }

    mutating func acknowledge() { needsNotice = false }
}
