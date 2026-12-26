import Foundation
import Security

// The origin is the account. Only the device ID is returned for display.
// The pairing flow never needs to read a saved bearer credential.
actor LocalPairs: PairStore {
    private enum Failure: Error { case keychain }

    private func query(_ site: DoorSite) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.halfsteady.qoo.mac-host.door.v1",
         kSecAttrAccount as String: site.origin,
         kSecAttrSynchronizable as String: false]
    }

    func identifier(for site: DoorSite) throws -> String? {
        var request = query(site)
        request[kSecReturnAttributes as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let row = result as? [String: Any],
              let data = row[kSecAttrGeneric as String] as? Data,
              let id = String(data: data, encoding: .utf8), id.utf8.count == 24,
              id.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else { throw Failure.keychain }
        return id
    }

    func add(_ pair: DevicePair) throws {
        var request = query(pair.site)
        request[kSecAttrLabel as String] = "Qoo Mac Host · " + pair.site.origin
        request[kSecAttrGeneric as String] = Data(pair.id.utf8)
        request[kSecValueData as String] = Data(pair.credential.utf8)
        try Task.checkCancellation()
        guard SecItemAdd(request as CFDictionary, nil) == errSecSuccess else { throw Failure.keychain }
    }

    func forget(_ site: DoorSite, id: String) throws {
        guard try identifier(for: site) == id else { throw Failure.keychain }
        try Task.checkCancellation()
        guard SecItemDelete(query(site) as CFDictionary) == errSecSuccess else { throw Failure.keychain }
    }
}
