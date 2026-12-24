import Foundation

private actor TestDriver: DocumentDriver {
    private(set) var effects = [UInt32]()
    var hold = false
    func pause() { hold = true }
    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> DocumentResult {
        if hold { try await Task.sleep(for: .seconds(5)) }
        try Task.checkCancellation()
        effects.append(request.target.id)
        if case .scroll = request.action { return DocumentResult() }
        return DocumentResult(caret: CGRect(x: 22, y: 37, width: 0, height: 14))
    }
}

extension MenuTests {
    static func inputChecks() async throws {
        let apps = FakeApps()
        apps.allowed = [
            SharedApp(bundle: "com.apple.TextEdit", name: "TextEdit",
                      path: "/System/Applications/TextEdit.app", requirement: Data([1])),
            SharedApp(bundle: "test.other", name: "Other", path: "/fake", requirement: Data([2]))
        ]
        let source = FakeWindows()
        apps.source = source
        source.authorized = true
        let info = WindowInfo(points: CGSize(width: 600, height: 500), title: "doc")
        let owner = WindowOwner(app: 1, pid: 3, launched: .distantPast)
        source.rows = [ListedWindow(number: 11, owner: owner, info: info),
                       ListedWindow(number: 12, owner: owner, info: info, role: 1, parent: 11),
                       ListedWindow(number: 13, owner: WindowOwner(app: 2, pid: 4, launched: .distantPast), info: info)]
        let human = ActorID(cursor: 3, who: 1), agent = ActorID(cursor: 1, who: 0)
        let point = Location(x: 12, y: 20, geometry: 1, held: 0)
        let old = Location(x: 12, y: 20, geometry: 2, held: 0)
        func key(_ n: UInt32, _ actor: ActorID, _ on: Bool = true) -> Viewer {
            .key(actor, n, 0, 97, on, false, 0, on ? "a" : "")
        }
        for reason in ["switch", "trust", "capture", "pause", "revoke", "lock", "stop", "disconnect", "focus"] {
            var reader = Framer(), packets = [Packet]()
            var status = InputStatus.viewOnly
            var time: TimeInterval = 10
            let driver = TestDriver()
            source.authorized = true
            let session = try AppSession(apps: apps, available: { true }, now: { time },
                                         inputStatus: { status }, driver: driver) { data in
                try reader.feed(data) { packets.append($0); return true }
            }
            func send(_ message: Viewer, _ id: UInt32 = 11) throws { try session.receive(id: id, message: message) }
            func expect(_ n: UInt32, _ result: InputOutcome, _ id: UInt32 = 11, line: Int = #line) throws {
                let expected = try Host.result(n, result.rawValue).packet(id: id)
                try check(packets.filter { $0 == expected }.count == 1, line: line)
            }
            let done = source.finished
            try send(.hello(0, "fake", 0, 0, 1, [1]), 0)
            try send(.show(true), 0)
            try session.tick()
            try await wait { source.finished > done }
            try send(.focus(human, true))
            try send(key(1, human))
            try expect(1, .unsupported)
            status = .allowed
            try session.refresh()
            try check(packets.last == Host.status(true, .allowed, 0, false).packet())
            try send(key(2, human))
            try expect(2, .denied)
            for id: UInt32 in [12, 13, 99] {
                try send(.focus(human, true), id)
                try send(key(id, human), id)
                try expect(id, .unsupported, id)
            }
            try send(.focus(human, true))
            try send(.button(human, 3, old, 0, true))
            try expect(3, .stale)
            try send(.button(human, 4, point, 0, true))
            try send(.leave(human))
            try expect(4, .dropped)
            try send(.button(human, 5, point, 0, true))
            try send(.button(human, 6, point, 0, false))
            let clicked = try Host.result(6, 0).packet(id: 11)
            try await wait { packets.contains(clicked) }
            try expect(5, .passed)
            try expect(6, .passed)
            let cursor = try Host.caret(22, 37, 14, 1).packet(id: 11)
            let hidden = try Host.caret(0, 0, 0, 1).packet(id: 11)
            try check(packets.contains(cursor) && cursor.kind == 0x8020 && cursor.body.count == 16)
            var fields = Fields(cursor.body)
            try check(fields.float() == 22 && fields.float() == 37 && fields.float() == 14 && fields.u32() == 1)
            try send(.focus(human, false))
            try check(packets.last == hidden)
            try send(.focus(human, true))
            try send(.focus(agent, true))
            try send(key(7, agent))
            try expect(7, .denied)
            try send(key(8, human))
            try send(key(9, human, false))
            let typed = try Host.result(8, 0).packet(id: 11)
            try await wait { packets.contains(typed) }
            try expect(9, .passed)
            await driver.pause()
            try send(key(10, human))
            try send(key(11, human))
            time += 1
            try send(.focus(agent, true))
            try send(.scroll(agent, 20, point, 0, 2, false, false))
            try expect(20, .denied)
            try await Task.sleep(for: .milliseconds(5))
            switch reason {
            case "switch": status = .viewOnly; try session.refresh()
            case "trust": status = .forbidden; try session.refresh()
            case "capture": source.authorized = false; try session.tick()
            case "pause": try send(.live(false))
            case "revoke": try send(.show(false), 1)
            case "lock": try session.restrictSharing(.locked)
            case "stop": try session.end("", code: 0)
            case "disconnect": session.peer.disconnect(); session.shutdown()
            default: try send(.focus(human, false))
            }
            try await Task.sleep(for: .milliseconds(5))
            if reason != "disconnect" {
                try check(packets.filter { $0 == hidden }.count == 2)
                try expect(10, .dropped)
                try expect(11, .dropped)
            }
            let effects = await driver.effects
            try check(effects == [11, 11])
            session.shutdown()
        }
        print("PASS input scope, focus, actor priority, stale clicks, paired results and nine cancellation paths")
    }
}
