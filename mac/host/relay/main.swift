import Foundation

do {
    guard Array(CommandLine.arguments.dropFirst()) == ["--stdio"] else {
        throw LocalError("usage: qoo-mac-host --stdio")
    }
    try runRelay()
} catch {
    try? FileHandle.standardError.write(contentsOf: Data("qoo-mac-host: \(error)\n".utf8))
    exit(relayFailureStatus(error))
}
