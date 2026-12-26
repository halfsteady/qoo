import Foundation
import Security

// The origin is the account. Only the device ID is returned for display.
// Only an explicit sharing request calls load. Read ID and data together.
actor LocalPairs: PairStore {
    private enum Failure: Error { case keychain }

    private func query(_ site: DoorSite) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: PairIndex.service,
         kSecAttrAccount as String: site.origin,
         kSecAttrSynchronizable as String: false]
    }

    func sites() throws -> [DoorSite] {
        var result: CFTypeRef?
        let status = SecItemCopyMatching(PairIndex.query as CFDictionary, &result)
        if status == errSecItemNotFound { return [] }
        guard status == errSecSuccess, let rows = result as? [[String: Any]] else { throw Failure.keychain }
        return PairIndex.sites(rows)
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

    func load(_ site: DoorSite, id: String) throws -> DevicePair {
        var request = query(site)
        request[kSecReturnAttributes as String] = true
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        try Task.checkCancellation()
        guard SecItemCopyMatching(request as CFDictionary, &result) == errSecSuccess,
              let row = result as? [String: Any],
              row[kSecAttrGeneric as String] as? Data == Data(id.utf8),
              let bytes = row[kSecValueData as String] as? Data,
              let credential = String(data: bytes, encoding: .utf8)
        else { throw Failure.keychain }
        return try DevicePair(site: site, id: id, credential: credential)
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
