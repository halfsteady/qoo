import Foundation

private actor TestDriver: DocumentDriver {
    private(set) var effects = [UInt32]()
    var failure: InputReason?
    func fail(_ reason: InputReason?) { failure = reason }
    var slow = false
    var typed = "", scrolled = [Double]()
    func slowDown() { slow = true }
    var hold = false
    func pause() { hold = true }
    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> DocumentResult {
        if let failure { throw failure }
        if slow {
            try await Task.sleep(for: .milliseconds(40))
            switch request.action {
            case .key(let key): typed += key.insertion ?? "?"
            case .scroll(_, let dy): scrolled.append(dy)
            case .click: throw InputOutcome.unsupported
            }
        }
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
        do {
            let driver = TestDriver()
            source.rows.append(ListedWindow(number: 14, owner: owner, info: info))
            defer { source.rows.removeLast() }
            var lines = [String](), packets = [Packet](), reader = Framer()
            apps.history = WindowHistory { lines.append($0) }
            let session = try AppSession(apps: apps, available: { true }, inputStatus: { .allowed },
                                         driver: driver) { data in
                try reader.feed(data) { packets.append($0); return true }
            }
            try session.receive(id: 0, message: .hello(0, "fake", 0, 0, 1, [1]))
            try session.receive(id: 0, message: .show(true))
            try session.tick()
            try await wait { source.finished > 0 }
            let flags = Dictionary(uniqueKeysWithValues: packets.filter { $0.kind == 0x20 }.map { ($0.id, $0.body.dropFirst(17).first ?? 255) })
            try check(flags == [11: 0, 12: 8, 13: 8, 14: 0])
            try session.receive(id: 11, message: .focus(human, true))
            let reasons: [InputReason] = [.front, .active, .offscreen, .offscreen, .front, .twin, .axwindows,
                                          .axmatch, .main, .focuswindow, .focuselement, .axread, .signature]
            for (i, reason) in reasons.enumerated() {
                await driver.fail(reason)
                let seq = UInt32(i + 1)
                try session.receive(id: 11, message: .key(human, seq, 0, 0, true, false, 0, "private marker"))
                let expected = try Host.result(seq, 1).packet(id: 11)
                try await wait { packets.contains(expected) }
                try check(lines.last?.hasSuffix("result=1 why=\(reason.rawValue)") == true)
            }
            await driver.fail(.active)
            try session.receive(id: 14, message: .focus(human, true))
            try session.receive(id: 14, message: key(40, human))
            let denied = try Host.result(40, 1).packet(id: 14)
            try await wait { packets.contains(denied) }
            let foreground = Host.notice(1, "TextEdit is in front on the Mac. Click another app there, then type here.")
            let offscreen = Host.notice(1, "Bring the TextEdit document onto the current Mac desktop, leave another app in front, then type here.")
            let expected = try [foreground.packet(id: 11), offscreen.packet(id: 11), foreground.packet(id: 14)]
            try check(packets.filter { $0.kind == expected[0].kind } == expected)
            try check(!lines.contains { $0.contains("private marker") })
            try check(InputReason.allCases.allSatisfy { $0.rawValue.allSatisfy { $0.isLowercase && $0.isASCII } })
            session.shutdown()
            apps.history = WindowHistory()
            print("PASS fixed diagnostics, no input text, unchanged RESULTs and one notice per cause and window")
        }
        for reason in ["switch", "trust", "capture", "pause", "revoke", "lock", "stop", "disconnect", "close"] {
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
            try send(key(2, agent))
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
            default: try send(.close)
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
        let driver = TestDriver()
        await driver.slowDown()
        var results = [UInt32: InputOutcome](), log = [String]()
        let window = InputWindow(id: 11, number: 11, owner: owner, app: apps.allowed[0], size: info.points, geometry: 1)
        var enabled = false
        let queue = InputQueue(driver: driver, history: WindowHistory { log.append($0) }, now: { 1 },
                               target: { enabled && $0 == 11 ? window : nil },
                               caret: { _, _ in }) { id, n, result in
            precondition(id == 11 && results.updateValue(result, forKey: n) == nil)
        }
        queue.receive(11, .focus(agent, true))
        queue.cancel()
        enabled = true
        var expected = ""
        for n: UInt32 in 1...300 {
            let code: UInt16 = n == 40 ? 36 : n == 180 ? 48 : 0
            let text = code == 0 ? String(n % 10) : ""
            expected += code == 36 ? "\n" : code == 48 ? "\t" : text
            queue.receive(11, .key(agent, n, code, 0, true, false, 0, text))
        }
        queue.receive(11, .focus(agent, false))
        queue.receive(21, .focus(agent, true))
        try await wait { results.count == 300 }
        let burst = await driver.typed
        try check(burst == expected && log.count == 2)
        queue.receive(11, .focus(agent, true))
        for n: UInt32 in 301...360 {
            queue.receive(11, key(n, agent))
            expected += "a"
            try await Task.sleep(for: .milliseconds(33))
        }
        try await wait { results.count == 360 }
        let text = await driver.typed
        try check(text == expected && results.values.allSatisfy { $0 == .passed })
        try check(log.allSatisfy { $0.hasPrefix("input=key ms=") && $0.hasSuffix(" result=0") })
        queue.receive(11, .key(agent, 361, 56, 0, true, false, 1, ""))
        queue.receive(11, .key(agent, 362, 56, 0, false, false, 0, ""))
        queue.receive(11, .scroll(agent, 363, point, 5, 0, false, false))
        for n: UInt32 in 364...366 { queue.receive(11, .scroll(agent, n, point, 3, 1, false, false)) }
        try await wait { results.count == 366 }
        let scrolls = await driver.scrolled
        try check(scrolls == [1, 2] && results.values.allSatisfy { $0 == .passed })
        queue.receive(11, .button(agent, 367, point, 0, true))
        queue.receive(11, .button(agent, 368, point, 0, false))
        queue.receive(11, key(369, agent))
        try await wait { results[369] == .dropped }
        queue.receive(11, key(370, agent))
        try await wait { results[370] == .passed }
        try check(results[367] == .unsupported && results[368] == .unsupported)
        print("PASS 40ms driver, 300 ordered keys then focus change, 30/s repeats, diagonal scroll and click recovery")
        print("PASS input scope, focus, actor priority, stale clicks, paired results and nine cancellation paths")
    }
}
