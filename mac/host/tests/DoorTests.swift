import Foundation
import Security

// The test process has no path to a real account, desktop or Keychain.
@main struct DoorTests {
    static func main() async {
        do {
            for address in ["ws://qoo.example", "http://qoo.example", "wss://qoo.example",
                            "https://bad@qoo.example", "https://qoo.example/other", "https://qoo.example?",
                            "https://qoo.example:0", "https://qoo.example:65536", "https://qoo.example#end",
                            "https://qoo.example%2F", "https://qoo.example:", "https://127.0.0.1"] {
                guard DoorSite(address) == nil else { throw DoorFailure.unexpected }
            }
            guard let valid = DoorSite(" https://QOO.example:6082/ "),
                  valid.endpoint(pair: true).absoluteString == "wss://qoo.example:6082/mac/pair",
                  valid.approvalPage.absoluteString == "https://qoo.example:6082/mac",
                  DoorSite("https://qoo.example:443") == DoorSite("https://qoo.example"),
                  (2...4).contains(CommandLine.arguments.count), let port = UInt16(CommandLine.arguments[1]), port != 0
            else { throw DoorFailure.unexpected }
            let anchor = try CommandLine.arguments.dropFirst(2).first.map { try Data(contentsOf: URL(fileURLWithPath: $0)) }
            let site = DoorSite(loopback: port, anchor: anchor)
            let pair = try await DoorLink.pair(site: site, name: "Disposable Mac") { offer in
                FileHandle.standardOutput.write(Data((offer.code + "\n").utf8))
            }
            let link = try await DoorLink.connect(pair)
            defer { link.close() }
            do {
                let duplicate = try await DoorLink.connect(pair)
                duplicate.close()
                throw DoorFailure.unexpected
            } catch DoorFailure.handshake(409) {}
            // A viewer can arrive long after the device connects. No host
            // HELLO until the first viewer bytes.
            var input = try await link.read()
            var reply = Data()
            let connection = try Connection { reply.append($0) }
            while true {
                try connection.feed(input) { id, message in
                    switch message {
                    case .hello: try connection.send(.status(false, .viewOnly, 0, false))
                    case .ping(let token): try connection.send(.pong(token))
                    case .icon: try connection.send(.icon(Data(repeating: 17, count: 140_000)), id: id)
                    default: throw DoorFailure.unexpected
                    }
                }
                try await link.write(reply)
                reply.removeAll()
                input = try await link.read()
            }
        } catch DoorFailure.handshake where CommandLine.arguments.count == 4 {
            let wrongName = CommandLine.arguments[3] == "name"
            guard let error = TrialTrust.rejection.withLock({ $0 }),
                  (error == Int(errSecHostNameMismatch)) == wrongName else {
                print("Expected a trust rejection", TrialTrust.rejection.withLock { $0 ?? 0 })
                exit(1)
            }
            print("PASS TLS rejection")
        } catch DoorFailure.closed(4001) {
            print("PASS removal signaled")
        } catch {
            // No request, URL, credentials, device names or server data.
            if case DoorFailure.handshake(let status) = error { print("Upgrade failed", status) }
            if case DoorFailure.closed(let code) = error { print("Socket closed", code) }
            print("Door trial failed")
            exit(1)
        }
    }
}
