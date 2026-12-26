import Foundation
import CoreGraphics

@MainActor final class FakeStream: WindowStream {
    let session: WindowSession
    let fail: () -> Void
    var stopped = false
    var configurations = [Pixels?]()
    init(_ session: WindowSession, _ failed: @escaping () -> Void) {
        self.session = session
        self.fail = failed
        session.configure = { [weak self] in self?.configurations.append($0) }
    }
    func checkTimeout() {}
    func stop() { stopped = true }
}

@MainActor final class FakeWindows: WindowSource {
    var captureGate: (() -> Bool)?
    private var granted = false
    var authorized: Bool {
        get { captureGate?() ?? granted }
        set { granted = newValue }
    }
    var rows = [ListedWindow]()
    var streams = [UInt32: FakeStream]()
    var hold = false
    var holding = false
    var holdAll = false
    var omitted = Set<UInt32>()
    var started = 0
    var finished = 0
    var fail = false
    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Set<UInt32>) {
        started += 1
        let result = rows
        // Simulate a framework lookup that completes despite cancellation.
        if hold && (!holding || holdAll) {
            holding = true
            while hold { await Task.yield() }
            holding = false
        }
        finished += 1
        if fail { throw VideoError("Unavailable") }
        return (result, omitted)
    }

    var verified = Set<WindowOwner>()
    func verifyAttachments(_ candidates: Set<WindowOwner>) async { verified = candidates }

    func attach(_ window: ListedWindow, session: WindowSession,
                failed: @escaping () -> Void) throws -> any WindowStream {
        let stream = FakeStream(session, failed)
        streams[window.number] = stream
        return stream
    }
}

extension MenuTests {
    // Simulate a surviving WindowServer window. The host can only prefer
    // the number it is given. A remapped wire ID belongs to one connection.
    static func placementChecks() async throws {
        let app = SharedApp(bundle: "test.app", name: "Sample", path: "/fake", requirement: Data([1]))
        let owner = WindowOwner(app: 1, pid: 7, launched: .distantPast)
        let info = WindowInfo(points: CGSize(width: 600, height: 500), title: "Sample")
        let row = ListedWindow(number: 34, owner: owner, info: info)
        let original = FakeApps()
        // Reconnect with the old history, then construct a fresh host model.
        for (index, apps) in [original, original, FakeApps()].enumerated() {
            let source = FakeWindows()
            source.authorized = true
            source.rows = [row]
            apps.allowed = [app]
            apps.source = source
            var ids = [UInt32]()
            var reader = Framer()
            let session = try AppSession(apps: apps, available: { true }) { data in
                try reader.feed(data) { packet in
                    if packet.kind == 0x20 { ids.append(packet.id) }
                    return true
                }
            }
            defer { session.shutdown() }
            try session.receive(id: 0, message: .hello(0, "fake", 0, 0, 1, [1]))
            try session.receive(id: 0, message: .show(true))
            try session.tick()
            try await wait { !ids.isEmpty }
            try check(ids == [row.number])
            if index == 0 {
                try session.receive(id: 1, message: .show(false))
                try session.receive(id: 1, message: .show(true))
                try session.tick()
                try await wait { ids.count == 2 }
                try check(ids[1] != row.number && ids[1] != 0)
                // A real number can collide with an earlier fallback.
                source.rows.append(ListedWindow(number: ids[1], owner: owner, info: info))
                try session.tick()
                try await wait { ids.count == 3 }
                try check(Set(ids).count == 3 && !ids.contains(0))
            }
        }
        print("PASS window placement hint on reconnect and fresh host, hide and show, fallback collision")
    }

    static func windowChecks() async throws {
        try await placementChecks()
        let source = FakeWindows()
        let apps = FakeApps()
        apps.source = source
        apps.allowed = ["one", "two"].map {
            SharedApp(bundle: "test." + $0, name: $0, path: "/fake/" + $0, requirement: Data([1]))
        }
        var packets = [Packet]()
        var discarded = [UInt32]()
        var reader = Framer()
        var now: TimeInterval = 0
        let session = try AppSession(apps: apps, available: { true }, now: { now },
                                     discard: { id, _ in discarded.append(id); return false }) { data in
            try reader.feed(data) { packets.append($0); return true }
        }
        func scan() async throws {
            let done = source.finished
            try session.tick()
            try await wait { source.finished > done }
        }
        try session.receive(id: 0, message: .hello(0, "fake", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.tick()
        try check(packets[1] == Host.status(false, .viewOnly, 0, false).packet())
        try check(source.started == 0)
        let one = WindowOwner(app: 1, pid: 3, launched: .distantPast)
        let two = WindowOwner(app: 2, pid: 4, launched: .distantPast)
        let unknown = WindowOwner(app: 99, pid: 5, launched: .distantPast)
        let bounds = CGRect(x: 0, y: 0, width: 600, height: 500)
        let dialog = CGRect(x: 30, y: 10, width: 300, height: 200)
        let info = WindowInfo(points: bounds.size, title: "Test")
        try check(WindowVisibility.admit(onScreen: true, alpha: 0.1, size: bounds.size))
        try check(!WindowVisibility.admit(onScreen: true, alpha: 0, size: bounds.size))
        try check(!WindowVisibility.admit(onScreen: false, alpha: 1, size: bounds.size))
        try check(!WindowVisibility.admit(onScreen: true, alpha: 1, size: CGSize(width: 1, height: 1)))
        try check(WindowVisibility.title("", fallback: "App") == "App")
        try check(WindowVisibility.title("  ", fallback: "App") == "App")
        try check(WindowVisibility.title("Title", fallback: "App") == "Title")
        try check(!WindowVisibility.warn(layer: Int(CGWindowLevelForKey(.popUpMenuWindow))))
        try check(!WindowVisibility.warn(layer: Int(CGWindowLevelForKey(.statusWindow))))
        try check(!WindowVisibility.warn(layer: Int(CGWindowLevelForKey(.mainMenuWindow))))
        source.authorized = true
        source.rows = [ListedWindow(number: 11, owner: one, info: info, visible: false)]
        try await scan()
        try check(source.streams.isEmpty && source.verified.isEmpty)
        let sheet = ListedWindow(number: 12, owner: one, info: WindowInfo(points: dialog.size, title: "Child"))
        let parent = ListedWindow(number: 11, owner: one, info: info)
        let other = ListedWindow(number: 21, owner: two, info: info)
        let evidence = WindowEvidence(pid: 3, frame: dialog, kind: .sheet, parent: bounds)
        var rows = [sheet, parent, other]
        try check(!WindowEvidence.resolve([evidence], frames: [11: bounds, 12: dialog, 21: bounds], rows: &rows))
        try check(rows[0].parent == 11 && rows[0].info.offset == dialog.origin)
        var ambiguous = [sheet, parent, ListedWindow(number: 13, owner: one, info: info)]
        try check(WindowEvidence.resolve([evidence], frames: [11: bounds, 12: dialog, 13: bounds], rows: &ambiguous))
        try check(!ambiguous.contains { $0.number == 12 })
        try check(rows.map(\.ax) == [.sheet, .unmatched, .unavailable])
        let standard = WindowEvidence(pid: 3, frame: bounds, kind: .standard, parent: nil)
        let floating = WindowEvidence(pid: 3, frame: dialog, kind: .floating, parent: nil)
        var matches = [sheet, parent, other]
        let frames: [UInt32: CGRect] = [11: bounds, 12: dialog, 21: bounds]
        try check(!WindowEvidence.resolve([standard, floating], frames: frames, rows: &matches))
        try check(matches.map(\.ax) == [.floating, .standard, .unavailable] && matches.map(\.role) == [5, 0, 0])
        try check(!WindowEvidence.resolve([standard, standard], frames: frames, rows: &matches))
        try check(matches[1].ax == .ambiguous && matches.count == 3)
        try check(!WindowEvidence.resolve([standard], frames: [11: bounds, 13: bounds], rows: &ambiguous))
        try check(ambiguous.map(\.ax) == [.ambiguous, .ambiguous])
        try check(WindowEvidence.Kind.subrole("PRIVATE APP VALUE") == .other)
        try check(WindowEvidence.Kind.subrole(nil) == .unknown)
        try check(WindowVisibility.sharing(nil) == .unknown && WindowVisibility.sharing(99) == .unknown)
        try check(WindowVisibility.sharing(0) == .none && WindowVisibility.sharing(1) == .readOnly)
        print("PASS local sharing mode and AX categories distinguish missing, unmatched and ambiguous evidence")
        source.authorized = true
        source.rows = rows + [ListedWindow(number: 22, owner: two, info: info, role: 1, parent: 11),
                              ListedWindow(number: 99, owner: unknown, info: info)]
        try await scan()
        try check(packets[4] == Host.status(true, .viewOnly, 0, false).packet())
        let announced = packets.filter { $0.kind == 0x20 }
        try check(announced.map(\.id) == [11, 21, 12] && packets.last?.kind == 0x25)
        var base = Fields(announced[0].body)
        var second = Fields(announced[1].body)
        var child = Fields(announced[2].body)
        try check(base.u32() == 1 && second.u32() == 2)
        let instance = try base.nonzero()
        try check(second.nonzero() != instance && child.u32() == 1 && child.u32() == instance)
        try check(child.u32() == 1 && child.u32() == 11 && child.u8() == 1 && child.u8() == 8)
        try check(child.float() == 30 && child.float() == 10)
        try check(source.streams.count == 3)
        print("PASS permission gate, two apps, confirmed sheet, ambiguous and cross-process parent rejected")

        let notices = packets.count
        source.rows = rows
        source.rows[1].visible = false
        try await scan()
        try check(source.streams[11]?.stopped == false && packets.count == notices && source.verified.isEmpty)
        source.omitted = [2]
        try await scan()
        try check(packets.count == notices)
        source.omitted = [1, 2]
        try await scan()
        try check(packets.count == notices + 1 && packets.last?.kind == 0x25)
        source.omitted = []
        source.rows[1].visible = true
        print("PASS first visibility, hidden window retention, title fallback and one notice per app")

        guard let a = source.streams[11], let b = source.streams[21], let c = source.streams[12]
        else { throw VideoError("Missing fake window") }
        let key = try AccessUnit(avc: [1, 0x65], prefix: 1) { [Data([7]), Data([8])] }
        func send(_ stream: FakeStream, token: UInt64? = nil) throws {
            try stream.session.publish(key, captured: 1, generation: token ?? stream.session.generation)
        }
        for _ in 0..<3 { try send(a); try send(b) }
        try check(packets.filter { $0.kind == 0x22 }.map(\.id) == [11, 21, 11, 21])
        try session.receive(id: 11, message: .shown(1, 20))
        try check(a.session.ready && !b.session.ready)
        let stale = a.session.generation
        try session.receive(id: 11, message: .live(false))
        try check(a.session.pixels == nil && a.configurations.count == 2 && a.configurations[1] == nil)
        try check(discarded == [11] && b.configurations.count == 1)
        try session.receive(id: 11, message: .live(true))
        try check(a.session.ready && a.session.needsKey)
        let count = packets.count
        try send(a, token: stale)
        try check(count == packets.count)
        try send(a)
        try session.receive(id: 21, message: .redraw)
        try check(b.session.ready && b.session.needsKey && !a.session.needsKey)
        try check(!session.peer.ended)
        print("PASS independent two-picture credit, SHOWN, LIVE, stale callbacks and REDRAW")

        source.rows[1].info = WindowInfo(points: CGSize(width: 700, height: 500), title: "Changed")
        try await scan()
        try check(source.streams[11] === a && a.session.points?.width == 700 && packets.last?.kind == 0x20)
        var resize = Fields(packets.last!.body)
        try check(resize.u32() == 1 && resize.u32() == instance && resize.u32() == 2)
        source.rows.removeFirst()
        try await scan()
        try check(c.stopped && packets.last == (try Host.windowGone.packet(id: 12)))
        source.rows[0] = ListedWindow(number: 11, owner: WindowOwner(app: 1, pid: 3, launched: .distantFuture), info: info)
        try await scan()
        try check(a.stopped && packets.suffix(2).map(\.kind) == [0x21, 0x20])
        try check(packets.last?.id != 11)
        var replacement = Fields(packets.last!.body)
        try check(replacement.u32() == 1 && replacement.nonzero() != instance)
        let after = packets.count
        a.fail()
        try send(a)
        try check(packets.count == after)
        // The in-flight snapshot still contains the window. Only a new,
        // successful lookup can tell a normal close from a broken stream.
        source.hold = true
        try session.tick()
        try await wait { source.started > source.finished }
        source.streams[11]?.fail()
        source.streams[11]?.fail()
        try check(packets.count == after + 1 && packets.last?.kind == 0x21)
        let failedID = packets[after].id
        try check(discarded.last == failedID && source.streams[11]?.stopped == true)
        source.hold = false
        try await wait { source.started == source.finished }
        try check(packets.count == after + 1)
        source.fail = true
        try await scan()
        try check(packets.count == after + 2 && packets.last == Host.notice(2, "Cannot update Mac windows. Retrying.").packet())
        source.fail = false
        try await scan()
        let failure = try Host.notice(2, "A Mac window could not be streamed. Show the app again to retry.").packet()
        try check(packets.count == after + 3 && packets.last == failure && !b.stopped && !session.peer.ended)
        try await scan()
        try check(packets.count == after + 3 && source.streams[11]?.stopped == true)
        print("PASS resize, recycled window and process numbers, one stream notice only after a fresh successful scan")
        try session.receive(id: 1, message: .show(true))
        try await scan()
        guard let restoredID = packets.last?.id else { throw VideoError("No restored window") }
        try check(packets.last?.kind == 0x20 && restoredID != failedID && source.streams[11]?.stopped == false)
        try session.receive(id: restoredID, message: .close)
        try check(packets.last == Host.windowGone.packet(id: restoredID))
        try await scan()
        try check(source.streams[11]?.stopped == true)
        try session.receive(id: 1, message: .open)
        try await scan()
        try check(packets.last?.kind == 0x20 && packets.last?.id != restoredID && source.streams[11]?.stopped == false)
        try session.receive(id: restoredID, message: .close)
        try check(source.streams[11]?.stopped == false && source.streams[21] === b && !b.stopped)
        print("PASS repeated SHOW restores a failed stream, OPEN restores viewer close under a fresh ID")

        let palette = ListedWindow(number: 23, owner: two,
                                   info: WindowInfo(points: CGSize(width: 66, height: 20), title: "Window"))
        source.rows.append(palette)
        try await scan()
        try check(packets.last?.kind == 0x20 && packets.last?.id == 23)
        let beforeClose = packets.count
        source.streams[23]?.fail()
        source.rows.removeLast()
        try await scan()
        try check(packets.count == beforeClose + 1 && packets.last == Host.windowGone.packet(id: 23))
        source.rows.append(palette)
        try await scan()
        try check(packets.count == beforeClose + 2 && packets.last?.kind == 0x20 && packets.last?.id != 23)
        source.streams[23]?.fail()
        try session.receive(id: 2, message: .show(true))
        try await scan()
        try check(packets.count == beforeClose + 4 && packets.suffix(2).map(\.kind) == [0x21, 0x20])
        source.rows.removeLast()
        try await scan()
        try check(packets.filter { $0 == failure }.count == 1 && source.streams[21] === b && !b.stopped)
        print("PASS small palette offered, normal close and explicit retry silent, sibling stream uninterrupted")

        source.hold = true
        source.rows.append(ListedWindow(number: 24, owner: two, info: info))
        try session.tick()
        try await wait { source.started > source.finished }
        apps.allowed.removeLast()
        try session.refresh()
        try check(b.stopped && discarded.contains(21) && packets.suffix(2).map(\.kind) == [0x21, 0x12])
        source.hold = false
        try await wait { source.finished == source.started }
        try check(source.streams[24] == nil)
        try session.receive(id: 1, message: .show(false))
        try session.receive(id: 1, message: .show(true))
        try await scan()
        try check(source.streams[11]?.stopped == false)
        source.authorized = false
        try session.tick()
        try check(source.streams[11]?.stopped == true && packets.last == (try Host.status(false, .viewOnly, 0, false).packet()))
        source.authorized = true
        try await scan()
        let stable = source.streams[11]
        source.fail = true
        try await scan()
        try check(stable?.stopped == false && packets.last?.kind == 0x25)
        let countAfterFailure = packets.count
        now += 4.9
        try await scan()
        source.fail = false
        try await scan()
        try check(packets.count == countAfterFailure && source.streams[11] === stable)
        source.fail = true
        try await scan()
        now += 5.1
        try await scan()
        try check(stable?.stopped == true && packets.last?.kind == 0x21)
        source.fail = false
        try await scan()
        let beforeTimeout = source.streams[11]
        source.hold = true
        source.rows = [ListedWindow(number: 51, owner: one, info: info)]
        try session.tick()
        try await wait { source.started > source.finished }
        now += 5.1
        source.rows = [parent]
        try session.tick()
        try check(beforeTimeout?.stopped == true)
        // The retry publishes even while the first request is stuck.
        try await wait { source.streams[11]?.stopped == false && source.holding }
        let recovered = source.streams[11]
        source.hold = false
        try await wait { source.finished == source.started }
        try check(source.streams[51] == nil && source.streams[11] === recovered && recovered?.stopped == false)
        print("PASS transient inventory errors keep places, prolonged failure and hung scan recover")
        try session.restrictSharing(.locked)
        try check(source.streams[11]?.stopped == true && packets.suffix(2).map(\.kind) == [3, 2])
        try check(packets.last?.body.first == 3)
        print("PASS uncheck while scanning, permission loss, list failure and lock stop streams")
        try await popupPacketChecks()
        try await discardChecks()
    }

    // The fixture supplies an explicit relationship. Exercise the actual
    // host protocol independently of how a Mac app establishes that link.
    private static func popupPacketChecks() async throws {
        let source = FakeWindows()
        source.authorized = true
        var packets = [Packet]()
        var reader = Framer()
        let peer = try Connection { data in
            try reader.feed(data) { packets.append($0); return true }
        }
        var lines = [String]()
        let history = WindowHistory { lines.append($0) }
        let windows = WindowSet(peer: peer, source: source, history: history, available: { true },
                                now: { 0 }, discard: { _, _ in false })
        defer { windows.stop() }
        try windows.begin(scale: 1)
        try windows.set(1, SharedApp(bundle: "test.app", name: "App", path: "/fake", requirement: Data([1])), shown: true)
        let owner = WindowOwner(app: 1, pid: 3, launched: .distantPast)
        var base = ListedWindow(number: 11, owner: owner, info: WindowInfo(points: CGSize(width: 600, height: 500), title: "A"))
        var popup = ListedWindow(number: 12, owner: owner, info: WindowInfo(points: CGSize(width: 60, height: 22),
                                 title: "B", offset: CGPoint(x: 160, y: 100)), role: 3, parent: 11)
        func scan(_ rows: [ListedWindow]) async throws {
            packets.removeAll()
            source.rows = rows
            let done = source.finished
            try windows.tick()
            try await wait { source.finished > done }
        }
        func checkPopup(x: Float, y: Float) throws {
            guard let packet = packets.last else { throw VideoError("Missing popup") }
            try check(packet.kind == 0x20 && packet.id == 12)
            var fields = Fields(packet.body)
            try check(fields.u32() == 1 && fields.u32() == 1 && fields.u32() == 1 && fields.u32() == 11)
            try check(fields.u8() == 3 && fields.u8() == 8 && fields.float() == x && fields.float() == y)
        }
        try await scan([popup, base])
        try check(packets.map(\.id) == [11, 12])
        try checkPopup(x: 160, y: 100)
        let stream = source.streams[12]
        base.info = WindowInfo(points: CGSize(width: 720, height: 500), title: "A")
        popup.info.offset = CGPoint(x: 280, y: 100)
        try await scan([popup, base])
        try check(packets.map(\.id) == [11, 12])
        try checkPopup(x: 280, y: 100)
        popup.info.offset = CGPoint(x: -5, y: 90)
        try await scan([base, popup])
        try check(packets.count == 1)
        try checkPopup(x: -5, y: 90)
        try await scan([base, popup])
        try check(packets.isEmpty && stream === source.streams[12] && stream?.configurations.count == 1)
        try await scan([popup])
        try check(stream?.stopped == true && !packets.contains { $0.kind == 0x20 })
        try check(Set(packets.filter { $0.kind == 0x21 }.map(\.id)) == [11, 12])
        print("PASS confirmed popup offsets updated in the same scan without restarting capture, orphan removed")

        try await scan([])
        lines.removeAll()
        func small(_ id: UInt32, _ width: Int, _ height: Int, _ ax: WindowEvidence.Kind = .unmatched) -> ListedWindow {
            let info = WindowInfo(points: CGSize(width: width, height: height), title: "Window")
            return ListedWindow(number: id, owner: owner, info: info, ax: ax)
        }
        let root = small(21, 600, 500, .standard)
        let badge = small(22, 66, 20)
        let compact = small(23, 400, 60)
        let palette = small(24, 66, 20, .floating)
        let tall = small(25, 400, 61)
        let wide = small(26, 401, 60)
        let off = small(27, 66, 20, .unavailable)
        let bubble = small(28, 76, 45)
        let rows = [root, badge, compact, palette, tall, wide, off, bubble]
        try await scan(rows)
        try check(packets.allSatisfy { $0.kind == 0x20 } && packets.map(\.id) == [21, 24, 25, 26, 27])
        try check(source.streams[22] == nil && source.streams[23] == nil && source.streams[28] == nil)
        try check(lines.filter { $0.contains("verdict=held") }.count == 3)
        try await scan(rows)
        try check(packets.isEmpty && lines.count == rows.count)
        print("PASS unmatched badge, bubble and 400 by 60 held silently, listed palette, AX off and larger windows offered")

        var changed = rows
        changed.removeLast() // The bubble goes away without a WINDOW_GONE.
        changed[1].ax = .unreadable
        changed[2].ax = .unreadable
        try await scan(changed)
        try check(packets.isEmpty && source.streams[22] == nil && source.streams[23] == nil)
        try check(lines.contains { $0.contains("number=22 ") && $0.contains("verdict=held") && $0.contains("ax=unreadable") })
        changed[1].ax = .standard
        changed[2] = small(23, 600, 500)
        try await scan(changed)
        try check(packets.map(\.id) == [22, 23])
        for packet in packets {
            try check(packet.kind == 0x20)
            var fields = Fields(packet.body)
            try check(fields.u32() == 1 && fields.u32() == 1 && fields.u32() == 1)
            try check(fields.u32() == 0 && fields.u8() == 0)
        }
        let expanded = source.streams[23]
        changed[1] = badge
        changed[2] = compact
        try await scan(changed)
        try check(packets.count == 1 && packets.last?.id == 23 && packets.last?.kind == 0x20)
        try check(expanded === source.streams[23] && source.streams[22]?.stopped == false)
        print("PASS AX outage holds, match or growth offers independent windows, later shrink keeps the stream")

        try await scan([])
        try await scan([root, badge])
        try check(packets.count == 1 && source.streams[22]?.stopped == true)
        try await scan([root, small(22, 66, 20, .unavailable)])
        try check(packets.count == 1 && packets.last?.kind == 0x20 && packets.last?.id != 22)
        try check(source.streams[22]?.stopped == false)
        print("PASS disappearance clears offer history, disabling AX releases a held window under a fresh ID")
    }

    static func historyChecks(folder: URL) async throws {
        let app = SharedApp(bundle: "org.fixture.test", name: "Example", path: "/fake/Test.app", requirement: Data([1]))
        let other = SharedApp(bundle: "org.fixture.other", name: "Other", path: "/fake/Other.app", requirement: Data([2]))
        let catalog = FakeApps()
        let source = FakeWindows()
        source.authorized = true
        catalog.source = source
        catalog.allowed = [app]
        var lines = [String]()
        catalog.history = WindowHistory { lines.append($0) }
        var time: TimeInterval = 0
        var packets = [Packet]()
        var reader = Framer()
        func connect() throws -> AppSession {
            let session = try AppSession(apps: catalog, available: { true }, now: { time }) { data in
                try reader.feed(data) { packets.append($0); return true }
            }
            try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
            try session.receive(id: 0, message: .show(true))
            return session
        }
        func scan(_ session: AppSession) async throws {
            let count = source.finished
            try session.tick()
            try await wait { source.finished > count }
        }
        let info = WindowInfo(points: CGSize(width: 123, height: 234), title: "PRIVATE TITLE")
        let launch = Date(timeIntervalSince1970: 1)
        let first = WindowOwner(app: 1, pid: 31, launched: launch)
        let renumbered = WindowOwner(app: 2, pid: 31, launched: launch)
        source.rows = [ListedWindow(number: 7, owner: first, info: info),
                       ListedWindow(number: 8, owner: first, info: info, layer: 101, excluded: .layer)]
        let initial = try connect()
        try await scan(initial)
        try await scan(initial)
        try check(lines.count == 2 && lines[0].contains("verdict=taken") && lines[1].contains("layer=101"))
        try check(source.streams[8] == nil)
        try check(lines[0].contains("sharing=unknown ax=unavailable"))
        let sent = packets.count
        source.rows[0].sharing = .none
        try await scan(initial)
        source.rows[0].ax = .unmatched
        try await scan(initial)
        try await scan(initial)
        try check(lines.count == 4 && lines.last?.contains("verdict=taken sharing=none ax=unmatched") == true)
        try check(source.streams[7]?.stopped == false && packets.count == sent)
        try initial.restrictSharing(.locked)
        catalog.allowed = [other, app]
        let resumed = try connect()
        let hidden = ListedWindow(number: 7, owner: renumbered, info: info, visible: false)
        source.rows = [hidden]
        try await scan(resumed)
        try check(packets.last?.kind == 0x20 && packets.last?.id == 7 && source.streams[7]?.stopped == false)
        try check(lines.contains { $0.contains("number=7") && $0.contains("onScreen=false verdict=kept") })
        try check(lines.contains { $0.contains("number=8") && $0.contains("verdict=gone") })
        try resumed.receive(id: 2, message: .show(false))
        try await scan(resumed) // Only the other app is subscribed.
        try resumed.receive(id: 2, message: .show(true))
        try await scan(resumed)
        try check(packets.last?.kind == 0x20 && packets.last?.id != 7 && source.streams[7]?.stopped == false)
        source.fail = true
        try await scan(resumed)
        time += 6
        try await scan(resumed)
        try check(source.streams[7]?.stopped == true)
        source.fail = false
        try await scan(resumed)
        try check(source.streams[7]?.stopped == false)
        let nextLaunch = WindowOwner(app: 2, pid: 31, launched: .distantFuture)
        source.rows = [ListedWindow(number: 7, owner: nextLaunch, info: info, visible: false)]
        try await scan(resumed)
        try check(source.streams[7]?.stopped == true && lines.last?.contains("verdict=gone") == true)
        source.rows = [ListedWindow(number: 7, owner: nextLaunch, info: info)]
        try await scan(resumed)
        try check(source.streams[7]?.stopped == false)
        source.rows = []
        try await scan(resumed)
        try check(lines.last?.contains("number=7") == true && lines.last?.contains("verdict=gone") == true)
        source.rows = [ListedWindow(number: 7, owner: nextLaunch, info: info, visible: false)]
        try await scan(resumed)
        try check(source.streams[7]?.stopped == true && lines.last?.contains("verdict=unseen") == true)
        try check(lines.allSatisfy { !$0.contains(info.title) && !$0.contains(app.path) })
        for field in ["verdict=", "sharing=", "ax="] {
            try check(!packets.contains { $0.body.range(of: Data(field.utf8)) != nil })
        }
        print("PASS hidden windows across lock, renumbering, SHOW and outages, forget missing and relaunched windows")

        source.holdAll = true
        source.hold = true
        source.rows = [ListedWindow(number: 56, owner: renumbered, info: info)]
        try resumed.tick()
        try await wait { source.started - source.finished == 1 }
        time += 5.1
        try resumed.tick()
        try await wait { source.started - source.finished == 2 }
        time += 5.1
        try resumed.tick()
        resumed.shutdown()
        let latest = try connect()
        for _ in 0..<10 {
            time += 6
            try latest.tick()
            await Task.yield()
        }
        try check(source.started - source.finished == 2 && packets.last?.kind == 0x25)
        source.hold = false
        try await wait { source.started == source.finished }
        try check(source.streams[56] == nil)
        try check(lines.filter { $0.contains("lookup timeout") }.count == 2)
        try check(lines.filter { $0.contains("lookup seconds=") }.count == 2)
        source.rows = [ListedWindow(number: 57, owner: renumbered, info: info)]
        try await scan(latest)
        try check(source.streams[57]?.stopped == false)
        latest.shutdown()
        print("PASS two outstanding lookups across reconnects, timeout log and recovery without stale results")

        let local = try Local(folder: folder.path)
        let url = folder.appendingPathComponent("windows.log")
        WindowLog.append(lines[0], to: local)
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        try check(attributes[.posixPermissions] as? Int == 0o600)
        try check(String(contentsOf: url, encoding: .utf8).contains("app=org.fixture.test number=7"))
        let handle = try FileHandle(forWritingTo: url)
        try handle.truncate(atOffset: UInt64(WindowLog.byteLimit))
        try handle.close()
        WindowLog.append("rotated", to: local)
        try check(String(contentsOf: url, encoding: .utf8) == "rotated\n")
        let target = folder.appendingPathComponent("other-file")
        try FileManager.default.moveItem(at: url, to: target)
        try FileManager.default.createSymbolicLink(at: url, withDestinationURL: target)
        WindowLog.append("refused", to: local)
        try check(String(contentsOf: target, encoding: .utf8) == "rotated\n")
        print("PASS local window log deduplication, no titles or wire leakage, owner mode, limit and symlink refusal")
    }

    private static func discardChecks() async throws {
        let pipe = Pipe()
        let output = Output(fd: pipe.fileHandleForWriting.fileDescriptor, pending: DispatchGroup())
        var completed = false
        output.completed = { completed = $0 == 0 }
        let one = try Packet(kind: 0x22, id: 1, body: Data(count: 70000)).framed()
        let two = try Packet(kind: 0x22, id: 2, body: Data([1])).framed()
        let control = try Host.windowGone.packet(id: 1).framed()
        try output.write(one)
        try output.write(two)
        try output.write(control)
        output.discard(window: 1, revoked: true)
        output.finish(0)
        try await wait { completed }
        try pipe.fileHandleForWriting.close()
        try check(pipe.fileHandleForReading.readToEnd() == two + control)
        print("PASS only revoked window pictures removed from the queued output")

        let blocked = Pipe()
        let fd = blocked.fileHandleForWriting.fileDescriptor
        try check(fcntl(fd, F_SETFL, O_NONBLOCK) == 0)
        let pending = DispatchGroup()
        let writer = Output(fd: fd, pending: pending)
        var results = [Int32]()
        writer.completed = { results.append($0) }
        try writer.write(Packet(kind: 0x22, id: 7, body: Data(count: 4 * 1024 * 1024)).framed())
        try await wait {
            var event = pollfd(fd: blocked.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
            return poll(&event, 1, 0) == 1
        }
        try check(writer.discard(window: 7, revoked: false))
        try check(!writer.discard(window: 8, revoked: true) && results.isEmpty)
        writer.discard(window: 7, revoked: true)
        try await wait { pending.wait(timeout: .now()) == .success }
        try check(results == [1])
        print("PASS partial picture survives normal close but aborts on revocation of that window")
    }
}
