import Foundation

func hex(_ text: String) -> Data {
    Data(stride(from: 0, to: text.count, by: 2).map { i in
        UInt8(text.dropFirst(i).prefix(2), radix: 16)!
    })
}

private func expect(_ pass: @autoclosure () throws -> Bool, line: Int = #line) throws {
    if try !pass() { throw ProbeError("Wire check failed at line \(line)") }
}

func packets(_ data: Data, stride: Int = 1) throws -> [Packet] {
    var pending = data
    var reader = Framer()
    var output = [Packet]()
    while !pending.isEmpty {
        let n = min(pending.count, stride)
        try reader.feed(pending.prefix(n)) {
            output.append($0)
            return true
        }
        pending.removeFirst(n)
    }
    try reader.finish()
    return output
}

private func event(_ data: Data) throws -> Viewer? {
    let all = try packets(data)
    guard all.count == 1 else { throw WireError.malformed }
    return try Viewer.decode(all[0])
}

func refused(_ bytes: Data, reason: UInt8 = 2, line: Int = #line) throws {
    do { _ = try event(bytes) }
    catch let error as WireError {
        try expect(error.reason == reason, line: line)
        return
    }
    throw ProbeError("Expected refusal at line \(line)")
}

func testWire() throws {
    // Independent examples from the Linux viewer, kept byte-for-byte.
    let window = hex("00000045002000000000000b000000010000000700000003000000000007000000000000000043fa400043a000004348000042c80000000000000000000041200000000d4772c3b6c39f6520e280932031")
    let button = hex("00000018013200000000000b000000020100000029414800004220000000000003080001")
    let key = hex("00000014013400000000000b00000002010000002b0008000000630100080000")
    let result = hex("00000005002600000000000b0000002902")
    let live = hex("00000001012500000000000b00")

    let w = WindowDescription(app: 1, instance: 7, geometry: 3, parent: 0,
                              role: 0, capabilities: 7, x: 0, y: 0, width: 500.5, height: 320,
                              minWidth: 200, minHeight: 100, maxWidth: 0, maxHeight: 0,
                              corner: 10, title: "Größe – 1")
    let actor = ActorID(cursor: 2, who: 1)
    let at = Location(x: 12.5, y: 40, geometry: 3, held: 8)
    try expect(Host.window(w).packet(id: 11).framed() == window)
    let selfParent = WindowDescription(app: 1, instance: 7, geometry: 3, parent: 11,
                                       role: 0, capabilities: 7, x: 0, y: 0, width: 500, height: 320,
                                       minWidth: 0, minHeight: 0, maxWidth: 0, maxHeight: 0,
                                       corner: 0, title: "")
    do {
        _ = try Host.window(selfParent).packet(id: 11)
        throw ProbeError("Window named itself as parent")
    } catch HostError.invalidMessage {}
    try expect(Host.result(41, 2).packet(id: 11).framed() == result)
    try expect(event(button) == .button(actor, 41, at, 0, true))
    try expect(event(key) == .key(actor, 43, 8, 99, true, false, 8, ""))
    try expect(event(live) == .live(false))
    try expect(packets(button + key + live, stride: 4096).count == 3)
    print("PASS five shared QMAC examples and split/coalesced reads")

    // Interleave a small control packet between two chunks of a picture.
    let bytes = Data(repeating: 0x55, count: 140000)
    let large = Packet(kind: 0x22, id: 11, body: bytes)
    let chunks = try large.framed()
    let split = 65536 + 12
    let combined = chunks.prefix(split) + result + chunks.dropFirst(split)
    try expect(packets(combined, stride: 7777) == [try packets(result)[0], large])
    try expect(event(hex("000000008123000000000000")) == nil)
    try expect(event(hex("00000002012500000000000bfeff")) == .live(true))
    let hello = hex("000000180101000000000000514d414300010000000043a00000434000003f8000000101")
    try expect(event(hello) == .hello(0, "", 320, 192, 1, [1]))
    var unknown = hello
    unknown.replaceSubrange(22..<30, with: Data(repeating: 0, count: 8))
    try expect(event(unknown) == .hello(0, "", 0, 0, 1, [1]))
    for start in [22, 26] {
        var partial = hello
        partial.replaceSubrange(start..<(start + 4), with: Data(repeating: 0, count: 4))
        try refused(partial)
    }
    var received = [Viewer]()
    let connection = try Connection { _ in }
    let bye = hex("000000030102000000000000000000")
    try connection.feed(hello + bye + live + hex("ffffffff0000000000000000")) { _, message in
        received.append(message)
    }
    try expect(connection.ended && received == [.hello(0, "", 320, 192, 1, [1])])
    var version = hello
    version[17] = 2
    try refused(version, reason: 1)
    try refused(hex("00100001012500000000000b"))
    try refused(hex("000000007fff000000000000"))
    try refused(hex("00000000012500000000000b"))
    try refused(hex("00000001012500000000000000"))
    try refused(hex("00000001012500010000000b00"))
    for (original, index, value) in [(button, 16, 3), (button, 20, 0), (button, 34, 3),
                                     (button, 21, 0x7f), (key, 20, 0), (key, 31, 2)] {
        var bad = original
        bad[index] = UInt8(value)
        try refused(bad)
    }
    var typed = key + [0x5a]
    typed[3] += 1
    typed[31] = 1
    try refused(typed)
    typed[29] = 0
    try expect(event(typed) == .key(actor, 43, 8, 99, true, false, 0, "Z"))
    typed[32] = 0xff
    try refused(typed)

    // The viewer can commit composed text without a physical key or key-up.
    // The next event must stand on its own.
    let composed = hex("00000016013400000000000b00000000000000002cffff000000000100000002c3a9")
    let anonymous = ActorID(cursor: 0, who: 0)
    let events = try packets(composed + live, stride: 7).compactMap(Viewer.decode)
    try expect(events == [.key(anonymous, 44, 0xffff, 0, true, false, 0, "é"), .live(false)])
    for bad in ["0000000043a00000434000003f800000", "000000017f800000434000003f800000",
                "000000017fc00000434000003f800000", "0000000143a000004340000040a00000"] {
        try refused(hex("00000010012000000000000b" + bad))
    }
    try expect((try? Host.result(0, 0).packet(id: 11)) == nil)
    try expect((try? Host.status(true, .allowed, 3, false).packet()) == nil)
    try expect((try? Host.window(w).packet()) == nil)
    try expect((try? Host.hello(String(repeating: "x", count: 65536)).packet()) == nil)
    print("PASS QMAC interleaving, limits, invalid fields, UTF-8 and extensions")

    // A local title or a transient window size must not cost other windows
    // their session. Include a multi-byte character at the truncation point.
    var replies = Data()
    let peer = try Connection { replies.append($0) }
    let prefix = String(repeating: "a", count: 1023)
    func description(width: Float, title: String) -> Host {
        .window(WindowDescription(app: 1, instance: 7, geometry: 3, parent: 0,
                                  role: 0, capabilities: 7, x: 0, y: 0, width: width, height: 320,
                                  minWidth: 0, minHeight: 0, maxWidth: 0, maxHeight: 0,
                                  corner: 0, title: title))
    }
    try peer.feed(hello + live) { _, message in
        if case .hello = message {
            try expect(!peer.send(description(width: 0.5, title: ""), id: 12))
            let title = prefix + "é" + String(repeating: "x", count: 70_000)
            try expect(peer.send(description(width: 500, title: title), id: 11))
        } else {
            try peer.send(.pong(42))
        }
    }
    try expect(packets(replies).map(\.kind) == [1, 0x20, 0x50])
    try expect(packets(replies)[1] == description(width: 500, title: prefix).packet(id: 11))
    do {
        try peer.feed(live) { _, _ in throw WireError.malformed }
        throw ProbeError("Lost callback error")
    } catch HostError.callback(.malformed) {}
    try expect(!peer.ended && packets(replies).count == 3)
    let ping = try Packet(kind: 0x150, id: 0, body: hex("0000000000000017")).framed()
    func answer(_ id: UInt32, _ message: Viewer) throws {
        guard case let .ping(token) = message else { throw ProbeError("Expected PING") }
        try peer.send(.pong(token))
    }
    try peer.feed(ping, receive: answer)
    try expect(!peer.ended && packets(replies).last == Host.pong(23).packet())
    // Retry buffered input without reading more bytes from the transport.
    do {
        try peer.feed(live + ping) { _, _ in throw HostError.invalidMessage }
        throw ProbeError("Lost local error")
    } catch HostError.invalidMessage {}
    try peer.feed(Data(), receive: answer)
    try expect(!peer.ended && packets(replies).count == 5)
    try expect(packets(replies).last == Host.pong(23).packet())
    try peer.finish()
    try expect(packets(replies).count == 5)
    print("PASS bounded window titles, skipped geometry and local error isolation")

    var credit = PictureCredit()
    try expect((try? credit.issue(key: false)) == nil)
    try expect(credit.issue(key: true) == 1)
    try expect(credit.issue(key: false) == 2)
    try expect(!credit.available)
    credit.shown(100)
    try expect(!credit.available)
    credit.shown(2)
    try expect(credit.issue(key: false) == 3)
    try expect(credit.issue(key: false) == 4)
    credit.reset(live: false)
    try expect(!credit.available)
    credit.reset(live: true)
    try expect(credit.issue(key: true) == 5)
    try expect(credit.issue(key: false) == 6)
    credit.shown(4)
    try expect(!credit.available)
    credit.shown(5)
    try expect(credit.available)
    print("PASS cumulative credit, two-picture cap, resume and stale acknowledgements")
}
