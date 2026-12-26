import Foundation
import Security

actor MemoryPairs: PairStore {
    private(set) var pair: DevicePair?
    private var extra = [DoorSite]()
    func include(_ sites: [DoorSite]) { extra = sites }
    func sites() -> [DoorSite] { (pair.map { [$0.site] } ?? []) + extra }
    func identifier(for site: DoorSite) -> String? { pair?.site == site ? pair?.id : nil }
    private(set) var loads = 0
    func load(_ site: DoorSite, id: String) throws -> DevicePair {
        loads += 1
        guard let pair, pair.site == site, pair.id == id else { throw DoorFailure.unexpected }
        return pair
    }
    func add(_ value: DevicePair) throws {
        guard pair == nil else { throw DoorFailure.unexpected }
        pair = value
    }
    func forget(_ site: DoorSite, id: String) throws {
        guard pair?.site == site, pair?.id == id else { throw DoorFailure.unexpected }
        pair = nil
    }
}

// The test process has no path to a real account, desktop or Keychain.
@main struct DoorTests {
    @MainActor static func selectFixture(_ session: WindowSession) throws {
        try session.select(bundle: "invalid.example.fixture", name: "Fixture",
                           window: WindowInfo(points: CGSize(width: 320, height: 240), title: "Sample"))
        let key = try AccessUnit(avc: [1, 0x65], prefix: 1) { [Data([7]), Data([8])] }
        try session.publish(key, captured: 123, generation: session.generation)
        let delta = try AccessUnit(avc: [1, 0x41], prefix: 1) { [] }
        try session.publish(delta, captured: 456, generation: session.generation)
    }

    @MainActor static func simulate(_ site: DoorSite, store: MemoryPairs, keep: Bool) async throws -> DevicePair {
        var pages = [URL]()
        let setup = PairSetup(store: store, computerName: "  Office Mac  ") { pages.append($0) }
        var stages = [TrialStage]()
        setup.progress = { stages.append($0) }
        guard setup.device == "Office Mac" else { throw DoorFailure.unexpected }
        for name in [nil, "   ", "line\nbreak", String(repeating: "x", count: 65)] {
            let fallback = PairSetup(store: store, computerName: name) { pages.append($0) }
            guard fallback.device == "My Mac" else { throw DoorFailure.unexpected }
        }
        func wait(_ expected: () -> Bool) async throws {
            for _ in 0..<1000 {
                if expected() { return }
                if case .failed = setup.step { throw DoorFailure.unexpected }
                try await Task.sleep(for: .milliseconds(10))
            }
            throw DoorFailure.unexpected
        }
        setup.enter("  https://qoo.example:6082/ \n")
        guard setup.address == "https://qoo.example:6082/" else { throw DoorFailure.unexpected }
        setup.enter(String(repeating: "w", count: DoorSite.addressLimit + 1))
        guard setup.step == .failed(.address) else { throw DoorFailure.unexpected }
        setup.reset()
        setup.discover()
        try await wait { setup.step == .edit }
        guard setup.sites.isEmpty, await store.loads == 0 else { throw DoorFailure.unexpected }
        stages = []
        for address in ["http://qoo.example:6082", " HTTP://qoo.example:6082/\n"] {
            setup.address = address
            setup.review()
            guard setup.step == .failed(.http),
                  pages.isEmpty else { throw DoorFailure.unexpected }
            setup.reset()
        }
        setup.address = "https://qoo.example/wrong"
        setup.review()
        guard setup.step == .failed(.address),
              pages.isEmpty else { throw DoorFailure.unexpected }
        setup.reset()
        guard stages == [.setupFailed, .setupFailed, .setupFailed] else { throw DoorFailure.unexpected }
        stages = []
        setup.review(site)
        try await wait { setup.step == .review }
        setup.device = "Disposable Mac"
        setup.pair()
        try await wait { !pages.isEmpty }
        guard case .compare(let code) = setup.step, pages == [site.approvalPage],
              await store.pair == nil else { throw DoorFailure.unexpected }
        FileHandle.standardOutput.write(Data((code + "\n").utf8))
        try await wait { if case .saved = setup.step { return true }; return false }
        guard stages == [.review, .requesting, .comparing, .saving, .paired],
              let pair = await store.pair, pair.site == site, setup.step == .saved(pair.id),
              let other = DoorSite("https://qoo.example:6082"),
              await store.identifier(for: other) == nil else { throw DoorFailure.unexpected }
        setup.reset()
        setup.address = ""
        await store.include([other])
        setup.discover()
        try await wait { setup.step == .edit }
        guard setup.address.isEmpty, setup.sites == [site, other], setup.site == nil,
              await store.loads == 0 else { throw DoorFailure.unexpected }
        setup.review(site)
        setup.cancelPending() // close during the manual site's attribute lookup
        try await wait { setup.step == .saved(pair.id) }
        setup.discover() // refresh after sharing with two saved sites
        setup.cancelPending()
        guard setup.checkingSite, setup.savedID == pair.id, setup.site == site else { throw DoorFailure.unexpected }
        try await wait { setup.step == .saved(pair.id) }
        guard setup.site == site, setup.sites == [site, other], await store.loads == 0 else {
            throw DoorFailure.unexpected
        }
        await store.include([])
        setup.reset()
        setup.address = ""
        setup.discover()
        setup.cancelPending() // close during initial discovery
        try await wait { setup.step == .saved(pair.id) }
        guard setup.address == site.origin, await store.loads == 0 else { throw DoorFailure.unexpected }
        setup.pair()
        guard pages.count == 1 && setup.step == .saved(pair.id) else { throw DoorFailure.unexpected }
        if keep { return pair }
        setup.requestForget()
        guard setup.step == .confirmForget(pair.id) else { throw DoorFailure.unexpected }
        setup.cancelForget()
        setup.forget()
        guard setup.step == .saved(pair.id), await store.pair != nil else { throw DoorFailure.unexpected }
        setup.requestForget()
        setup.forget()
        try await wait { setup.step == .review }
        guard await store.pair == nil else { throw DoorFailure.unexpected }
        // If a site disappears during sharing, leave the other site unselected.
        try await store.add(pair)
        setup.reset()
        setup.review(site)
        try await wait { setup.step == .saved(pair.id) }
        try await store.forget(site, id: pair.id)
        await store.include([other])
        setup.discover()
        try await wait { setup.step == .edit }
        guard setup.site == nil, setup.sites == [other], await store.loads == 0 else { throw DoorFailure.unexpected }
        await store.include([])
        return pair
    }

    static func main() async {
        do {
            let lookup = PairIndex.query
            let rows = ["https://z.example", "https://a.example", "https://a.example", "http://bad.example"].map {
                [kSecAttrService as String: PairIndex.service, kSecAttrAccount as String: $0]
            }
            guard lookup[kSecReturnAttributes as String] as? Bool == true,
                  lookup[kSecReturnData as String] == nil, lookup[kSecValueData as String] == nil,
                  lookup[kSecAttrService as String] as? String == PairIndex.service,
                  PairIndex.sites(rows + [[kSecAttrService as String: "other", kSecAttrAccount as String: "https://b.example"]])
                    .map(\.origin) == ["https://a.example", "https://z.example"]
            else { throw DoorFailure.unexpected }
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
            if CommandLine.arguments.count == 4 {
                _ = try await DoorLink.pair(site: site, name: "Disposable Mac") { _ in }
                throw DoorFailure.unexpected
            }
            let store = MemoryPairs()
            let folder = ProcessInfo.processInfo.environment["QOO_DOOR_FIXTURE"]
            let pair = try await simulate(site, store: store, keep: folder != nil)
            if let folder {
                try await sharing(site, id: pair.id, store: store, folder: folder)
                return
            }
            let link = try await DoorLink.connect(pair)
            defer { link.close() }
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
