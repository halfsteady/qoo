import Foundation

@MainActor private final class FakeStream: WindowStream {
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

@MainActor private final class FakeWindows: WindowSource {
    var authorized = false
    var rows = [ListedWindow]()
    var streams = [UInt32: FakeStream]()
    var hold = false
    var started = 0
    var finished = 0
    var fail = false
    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Bool) {
        started += 1
        let result = rows
        // Simulate a framework lookup that completes despite cancellation.
        while hold { await Task.yield() }
        finished += 1
        if fail { throw VideoError("Unavailable") }
        return (result, false)
    }

    func attach(_ window: ListedWindow, session: WindowSession,
                failed: @escaping () -> Void) throws -> any WindowStream {
        let stream = FakeStream(session, failed)
        streams[window.number] = stream
        return stream
    }
}

extension MenuTests {
    static func windowChecks() async throws {
        let source = FakeWindows()
        let apps = FakeApps()
        apps.source = source
        apps.allowed = ["one", "two"].map {
            SharedApp(bundle: "test." + $0, name: $0, path: "/fake/" + $0, requirement: Data([1]))
        }
        var packets = [Packet]()
        var discarded = [UInt32]()
        var reader = Framer()
        let session = try AppSession(apps: apps, available: { true },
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
        let sheet = ListedWindow(number: 12, owner: one, info: WindowInfo(points: dialog.size, title: "Child"))
        let parent = ListedWindow(number: 11, owner: one, info: info)
        let other = ListedWindow(number: 21, owner: two, info: info)
        let evidence = WindowEvidence(pid: 3, frame: dialog, role: 1, parent: bounds)
        var rows = [sheet, parent, other]
        try check(!WindowEvidence.resolve([evidence], frames: [11: bounds, 12: dialog, 21: bounds], rows: &rows))
        try check(rows[0].parent == 11 && rows[0].info.offset == dialog.origin)
        var ambiguous = [sheet, parent, ListedWindow(number: 13, owner: one, info: info)]
        try check(WindowEvidence.resolve([evidence], frames: [11: bounds, 12: dialog, 13: bounds], rows: &ambiguous))
        try check(!ambiguous.contains { $0.number == 12 })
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
        try check(child.u32() == 1 && child.u32() == 11 && child.u8() == 1 && child.u8() == 0)
        try check(child.float() == 30 && child.float() == 10)
        try check(source.streams.count == 3)
        print("PASS permission gate, two apps, confirmed sheet, ambiguous and cross-process parent rejected")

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
        source.streams[11]?.fail()
        try check(packets.suffix(2).map(\.kind) == [0x21, 0x25] && !b.stopped && !session.peer.ended)
        print("PASS resize and close, recycled window and process numbers, isolated stream failure")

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
        source.fail = true
        try await scan()
        try check(source.streams[11]?.stopped == true && packets.last?.kind == 0x25)
        source.fail = false
        try await scan()
        try session.restrictSharing(.locked)
        try check(source.streams[11]?.stopped == true && packets.suffix(2).map(\.kind) == [3, 2])
        try check(packets.last?.body.first == 3)
        print("PASS uncheck while scanning, permission loss, list failure and lock stop streams")
        try await discardChecks()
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
