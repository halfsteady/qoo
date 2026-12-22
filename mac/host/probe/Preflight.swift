import ApplicationServices
import Security

// Read-only. Never ask macOS to grant either permission.
func preflight() {
    var attributes = SessionAttributeBits()
    let status = SessionGetInfo(callerSecuritySession, nil, &attributes)
    if status == errSecSuccess {
        print("graphics-session=\(attributes.contains(.sessionHasGraphicAccess))")
    } else {
        print("graphics-session=unknown error=\(status)")
    }
    let session = CGSessionCopyCurrentDictionary() as? [String: Any]
    func flag(_ key: String) -> String {
        (session?[key] as? Bool).map(String.init) ?? "unknown"
    }
    print("console=\(flag(kCGSessionOnConsoleKey)) login-complete=\(flag(kCGSessionLoginDoneKey))")
    var count: UInt32 = 0
    if CGGetActiveDisplayList(0, nil, &count) == .success {
        print("active-displays=\(count)")
    } else {
        print("active-displays=unknown")
    }
    print("screen-recording=\(CGPreflightScreenCaptureAccess())")
    print("accessibility=\(AXIsProcessTrusted())")
}
