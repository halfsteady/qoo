import Foundation

// No running apps, UI, event sources, actual input, permissions or sockets.
@MainActor private final class FakePort: ForegroundPort {
    let doubleClickInterval: TimeInterval = 0.5
    var requests = [@MainActor () -> Void]()
    var effects = [String]()
    var evidence = WindowTurn.Evidence.blocked(.missingEvidence)
    func permits(_ app: SharedApp) -> Bool { app.bundle.hasPrefix("fixture.") }
    func identifiesPerson(_ actor: ActorID) -> Bool { actor.cursor == 3 }
    func requestFront(_ window: InputWindow, at point: CGPoint, ready: @escaping @MainActor () -> Void) {
        precondition(point == CGPoint(x: 10, y: 12))
        requests.append(ready)
    }
    func check(_ window: InputWindow, action: ForegroundAction) -> WindowTurn.Evidence { evidence }
    func cancelSelection(in window: InputWindow) { effects.append("cancel \(window.id)") }
    func apply(_ action: ForegroundAction, in window: InputWindow) -> Bool {
        switch action {
        case .click(_, let button, let count):
            let label = button == 1 ? "right" : count == 2 ? "double" : "click"
            effects.append("\(label) \(window.id)")
        case .shortcut(let command): effects.append("\(command) \(window.id)")
        case .key: effects.append("key \(window.id)")
        case let .scroll(_, dx, dy, finger, end):
            effects.append("scroll \(window.id) \(dx) \(dy) \(finger) \(end)")
        case let .selection(phase, _): effects.append("\(phase) \(window.id)")
        }
        return true
    }
}

struct NoDocuments: DocumentDriver {
    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> DocumentResult {
        fatalError("Unexpected fallback to the document driver")
    }
}

extension MenuTests {
    static func foregroundChecks() async throws {
        try workflowChecks()
        let port = FakePort()
        let human = ActorID(cursor: 3, who: 1)
        func fixture(_ id: UInt32) -> InputWindow {
            let app = SharedApp(bundle: "fixture.\(id)", name: "Fake", path: "/fake", requirement: Data())
            let owner = WindowOwner(app: id, pid: Int32(id), launched: .distantPast)
            return InputWindow(id: id, number: id, owner: owner, app: app,
                               size: CGSize(width: 200, height: 100), geometry: 1)
        }
        let a = fixture(1), b = fixture(2)
        var results = [UInt32: InputOutcome]()
        var notices = [TypingNotice]()
        var time: TimeInterval = 0
        let queue = InputQueue(driver: NoDocuments(), history: WindowHistory(), now: { time },
                               target: { $0 == 1 ? a : b },
                               notify: { _, notice in notices.append(notice) },
                               caret: { _, _ in }) { _, sequence, result in
            precondition(results.updateValue(result, forKey: sequence) == nil)
        }
        func click(_ id: UInt32, _ n: UInt32, by actor: ActorID, geometry: UInt32 = 1) {
            let p = Location(x: 10, y: 12, geometry: geometry, held: 0)
            queue.receive(id, .focus(actor, true))
            queue.receive(id, .button(actor, n, p, 0, true))
            queue.receive(id, .button(actor, n + 1, p, 0, false))
        }
        func key(_ id: UInt32, _ n: UInt32) {
            queue.receive(id, .key(human, n, 0, 97, true, false, 0, "a"))
        }

        click(1, 1, by: human)
        queue.foreground.setLocally(port)
        click(1, 3, by: ActorID(cursor: 3, who: 0))
        click(1, 5, by: ActorID(cursor: 3, who: 2))
        click(1, 7, by: ActorID(cursor: 4, who: 1))
        precondition((1...8).allSatisfy { results[UInt32($0)] == .denied })
        click(1, 9, by: human, geometry: 2)
        precondition(results[9] == .stale && port.requests.isEmpty)
        click(1, 11, by: human)
        key(1, 13)
        key(1, 14)
        precondition(results[13] == .denied && results[14] == .denied && notices == [.clickAgain])
        port.evidence = .front(a)
        time = 0.299
        port.requests[0]()
        port.requests[0]()
        key(1, 15)
        precondition(results[11] == .passed && results[12] == .passed && results[15] == .passed)
        click(2, 16, by: human)
        port.evidence = .front(b)
        port.requests[1]()
        key(2, 18)
        precondition(port.effects == ["click 1", "key 1", "click 2", "key 2"])
        queue.interruptForeground(.localClick)
        key(2, 19)
        precondition(results[19] == .denied && port.requests.count == 2)
        click(1, 20, by: human)
        queue.interruptForeground(.localClick)
        click(1, 22, by: human)
        port.evidence = .front(a)
        port.requests[2]()
        precondition(results[20] == .dropped && results[21] == .dropped && results[22] == nil)
        port.requests[3]()
        precondition(results[22] == .passed && results[23] == .passed)
        time = 1
        click(2, 24, by: human)
        time = 1.300
        port.evidence = .front(b)
        queue.tick()
        port.requests[4]()
        precondition(results[24] == .dropped && results[25] == .dropped && notices.last == .clickMissed)
        click(1, 26, by: human)
        port.evidence = .blocked(.password)
        port.requests[5]()
        key(1, 28)
        precondition(results[26] == .dropped && results[28] == .denied)
        click(2, 29, by: human)
        queue.interruptForeground(.permissionLost)
        port.requests[6]()
        precondition(!queue.foreground.enabled && results[29] == .dropped)
        precondition(port.effects.count == 5 && results.count == 30)
        print("PASS synthetic queue, 30 unique results, two apps, 300 ms limit, notices, no agent or unknown input")

        let gestures = FakePort()
        queue.foreground.setLocally(gestures)
        let p = Location(x: 10, y: 12, geometry: 1, held: 0)
        let moved = Location(x: 32, y: 14, geometry: 1, held: 0)
        let wheel = Viewer.scroll(human, 31, p, -4, 22, true, false)
        queue.receive(1, wheel)
        try check(results[31] == .denied && gestures.requests.isEmpty)
        time = 2
        click(1, 32, by: human)
        time = 2.12
        click(1, 34, by: human)
        try check(gestures.requests.count == 1 && gestures.effects.isEmpty)
        gestures.evidence = .front(a)
        gestures.requests[0]()
        gestures.requests[0]()
        try check(gestures.effects == ["click 1", "double 1"])
        try check((32...35).allSatisfy { results[UInt32($0)] == .passed })
        queue.receive(2, .scroll(human, 36, p, 0, 1, false, false))
        try check(results[36] == .denied && gestures.requests.count == 1)
        queue.receive(1, .scroll(human, 37, p, -4, 22, true, false))
        queue.receive(1, .scroll(human, 38, p, 0, 0, true, true))
        try check(gestures.effects.suffix(2) == ["scroll 1 -4.0 22.0 true false", "scroll 1 0.0 0.0 true true"])
        queue.receive(1, .button(human, 39, p, 0, true))
        queue.receive(1, .motion(human, moved))
        queue.receive(1, .motion(human, p))
        queue.receive(1, .button(human, 40, p, 0, false))
        try check(gestures.effects.suffix(4) == ["press 1", "move 1", "move 1", "release 1"])
        queue.receive(1, .button(human, 41, p, 0, true))
        queue.receive(1, .motion(human, moved))
        gestures.evidence = .front(b)
        queue.receive(1, .motion(human, moved))
        queue.receive(1, .button(human, 42, moved, 0, false))
        try check(gestures.effects.suffix(3) == ["press 1", "move 1", "cancel 1"])
        try check(results[41] == .dropped && results[42] == .denied)
        queue.receive(1, .scroll(human, 43, p, 1, 1, false, false))
        try check(results[43] == .denied && gestures.requests.count == 1)
        gestures.evidence = .front(a)
        click(1, 44, by: human)
        gestures.requests[1]()
        time += 0.6
        click(1, 46, by: human)
        time += 0.1
        click(1, 48, by: human)
        try check(gestures.effects.suffix(3) == ["click 1", "click 1", "double 1"])
        queue.receive(1, .button(human, 50, p, 0, true))
        queue.receive(1, .motion(human, moved))
        queue.interruptForeground(.localClick)
        queue.receive(1, .button(human, 51, moved, 0, false))
        try check(gestures.effects.last == "cancel 1" && results.count == 51)
        print("PASS synthetic scroll, double click during and after activation, selection and local cancellation")

        // Exercise real STATUS, RESULT and NOTICE encoding with a fake
        // catalog, window source and foreground port. No host launch.
        let apps = FakeApps(), source = FakeWindows()
        apps.allowed = [a.app, b.app]
        apps.source = source
        source.authorized = true
        source.rows = [a, b].map {
            ListedWindow(number: $0.number, owner: $0.owner, info: WindowInfo(points: $0.size, title: "sample"))
        }
        var popup = InputWindow(id: 3, number: 3, owner: a.owner, app: a.app, size: a.size, geometry: 1)
        popup.popupParent = 1
        source.rows.append(ListedWindow(number: 3, owner: a.owner,
            info: WindowInfo(points: a.size, title: "Menu"), role: 2, parent: 1))
        var reader = Framer(), packets = [Packet]()
        var status = InputStatus.allowed
        let session = try AppSession(apps: apps, available: { true }, inputStatus: { status },
                                     driver: NoDocuments()) { data in
            try reader.feed(data) { packets.append($0); return true }
        }
        defer { session.shutdown() }
        try session.receive(id: 0, message: .hello(0, "fixture", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.tick()
        try await wait { source.streams.count == 3 }
        let typing = Viewer.key(human, 40, 0, 97, true, false, 0, "a")
        try session.receive(id: 1, message: typing)
        try check(packets.last == Host.result(40, 3).packet(id: 1))
        let driver = FakePort()
        try session.setForeground(driver)
        try check(packets.last == Host.status(true, .allowed, 0, true).packet())
        let point = Location(x: 10, y: 12, geometry: 1, held: 0)
        try session.receive(id: 1, message: .focus(human, true))
        try session.receive(id: 1, message: .button(human, 41, point, 0, true))
        try session.receive(id: 1, message: .button(human, 42, point, 0, false))
        try check(driver.requests.count == 1)
        driver.evidence = .front(a)
        driver.requests[0]()
        try check(packets.last == Host.result(42, 0).packet(id: 1))
        try session.receive(id: 1, message: .button(human, 50, point, 1, true))
        try session.receive(id: 1, message: .button(human, 51, point, 1, false))
        driver.evidence = .attached(parent: a, surface: popup)
        try session.receive(id: 1, message: .focus(human, false))
        try session.receive(id: 3, message: .focus(human, true))
        try session.receive(id: 3, message: .button(human, 52, point, 0, true))
        try session.receive(id: 3, message: .button(human, 53, point, 0, false))
        try check(driver.effects == ["click 1", "right 1", "click 3"] && driver.requests.count == 1)
        try session.receive(id: 1, message: .focus(human, true))
        try session.receive(id: 1, message: .scroll(human, 54, point, 0, 1, false, false))
        try check(packets.last == Host.result(54, 1).packet(id: 1))
        driver.evidence = .front(a)
        try session.receive(id: 1, message: .key(human, 55, 0, 97, true, false, 0, "a"))
        try check(driver.effects.last == "key 1")
        session.interruptForeground(.localClick)
        try session.receive(id: 1, message: .key(human, 43, 0, 97, true, false, 0, "a"))
        try check(packets.last == Host.result(43, 1).packet(id: 1))
        try check(packets.dropLast().last == Host.notice(1, TypingNotice.clickAgain.rawValue).packet(id: 1))
        status = .viewOnly
        try session.refresh()
        status = .allowed
        try session.refresh()
        try check(packets.last == Host.status(true, .allowed, 0, false).packet())
        try check(driver.effects == ["click 1", "right 1", "click 3", "key 1"])
        print("PASS simulated app session, foreground STATUS, click RESULT, takeover NOTICE, no automatic re-enable")
    }
}
