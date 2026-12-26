import Foundation
import Security
import Synchronization

// Compiled only into door-tests. The anchor applies to this trust
// evaluation, never to the system, a user keychain, or another request.
enum TrialTrust {
    static let rejection = Mutex<Int?>(nil)
    static func evaluate(_ challenge: URLAuthenticationChallenge, anchor: Data,
                         completion: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.host == "127.0.0.1", let trust = space.serverTrust,
              let ca = SecCertificateCreateWithData(nil, anchor as CFData),
              SecTrustSetAnchorCertificates(trust, [ca] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess else {
            return completion(.cancelAuthenticationChallenge, nil)
        }
        // Keep URLSession's SSL policy and expected hostname intact.
        var error: CFError?
        guard SecTrustEvaluateWithError(trust, &error) else {
            if let error { rejection.withLock { $0 = CFErrorGetCode(error) } }
            return completion(.cancelAuthenticationChallenge, nil)
        }
        completion(.useCredential, URLCredential(trust: trust))
    }
}
