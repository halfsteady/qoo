import Foundation
import Security

// Discovery uses only the attributes of this host's non-syncing service.
// Keep the query separate from the credential lookup for explicit shares.
enum PairIndex {
    static let service = "com.halfsteady.qoo.mac-host.door.v1"
    static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrSynchronizable as String: false,
         kSecMatchLimit as String: kSecMatchLimitAll,
         kSecReturnAttributes as String: true]
    }

    static func sites(_ rows: [[String: Any]]) -> [DoorSite] {
        var seen = Set<String>()
        return rows.compactMap { row -> DoorSite? in
            guard row[kSecAttrService as String] as? String == service,
                  let account = row[kSecAttrAccount as String] as? String,
                  let site = DoorSite(account), site.origin == account,
                  seen.insert(account).inserted else { return nil }
            return site
        }.sorted { $0.origin < $1.origin }
    }
}
