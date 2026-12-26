import Foundation

// The test process has no path to a real account, desktop or Keychain.
@main struct DoorTests {
    static func main() async {
        do {
            guard CommandLine.arguments.count == 2, let port = UInt16(CommandLine.arguments[1]), port != 0
            else { throw DoorFailure.unexpected }
            let pair = try await DoorLink.pair(port: port) { offer in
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
