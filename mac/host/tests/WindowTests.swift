import VideoToolbox

private func check(_ value: Bool, line: Int = #line) throws {
    guard value else { throw VideoError("Window test failed at line \(line)") }
}

private func synthetic(_ size: Pixels, luma: Int32) throws -> CVPixelBuffer {
    var output: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, size.width, size.height,
        kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &output), "Test frame")
    guard let output else { throw VideoError("No test frame") }
    try requireOK(CVPixelBufferLockBaseAddress(output, []), "Lock test frame")
    defer { CVPixelBufferUnlockBaseAddress(output, []) }
    for plane in 0...1 {
        let bytes = CVPixelBufferGetBytesPerRowOfPlane(output, plane) * CVPixelBufferGetHeightOfPlane(output, plane)
        memset(CVPixelBufferGetBaseAddressOfPlane(output, plane)!, plane == 0 ? luma : 128, bytes)
    }
    return output
}

@MainActor private final class Replies {
    private var reader = Framer()
    private(set) var packets = [Packet]()
    var pictures: [Packet] { packets.filter { $0.kind == 0x22 } }
    func write(_ data: Data) throws {
        try reader.feed(data) { packet in
            packets.append(packet)
            return true
        }
    }

    func waitForPicture(_ n: Int, key: Bool, geometry: UInt32, serial: UInt32,
                        pixels: Pixels, points: CGSize) async throws {
        for _ in 0..<300 where pictures.count < n { try await Task.sleep(for: .milliseconds(10)) }
        try check(pictures.count == n)
        var f = Fields(pictures[n - 1].body)
        try check(f.u32() == n && f.u32() == geometry && f.u32() == serial)
        try check(f.u8() == 1)
        let isKey = try f.flag()
        try check(!key || isKey)
        try check(f.u16() == pixels.width && f.u16() == pixels.height)
        try check(f.float() == Float(points.width) && f.float() == Float(points.height))
        let timestamp: UInt64 = try f.read()
        try check(timestamp > 0 && f.u32() == 1)
    }
}

@main struct WindowTests {
    // A viewer listing apps never sends SHOW. A viewer asking by name
    // sends SHOW for the advertised app only after seeing APP.
    @MainActor static func testCatalogue() throws {
        let replies = Replies()
        let session = try WindowSession(output: replies.write)
        var starts = 0
        session.configure = { if $0 != nil { starts += 1 } }
        try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
        try session.select(bundle: "com.example.test", name: "Test",
                           window: WindowInfo(points: CGSize(width: 640, height: 384), title: "Private"))
        try session.receive(id: 0, message: .ping(1))
        try check(replies.packets.map(\.kind) == [1, 3, 0x10, 0x50])
        try check(replies.packets[1] == Host.status(true, false, 0, false).packet())
        try check(replies.packets[2] == Host.app("com.example.test", "Test", true).packet(id: 1))
        try check(replies.packets[3] == Host.pong(1).packet())
        try session.receive(id: 2, message: .show(true))
        try session.receive(id: 2, message: .open)
        try check(starts == 0 && !session.ready && replies.packets.count == 4)
        try session.receive(id: 1, message: .show(true))
        try session.receive(id: 1, message: .show(true))
        try check(starts == 1 && session.ready && replies.packets.count == 5)
        try check(replies.packets.last?.kind == 0x20)
        try session.end()
        print("PASS catalogue order, no capture until matching SHOW and no duplicate stream")
    }

    @MainActor static func main() async throws {
        try testCatalogue()
        for points in [CGSize(width: 5120, height: 2880), CGSize(width: 2960, height: 2976),
                       CGSize(width: 1, height: 32768), CGSize(width: 32768, height: 32768)] {
            let p = Pixels.fit(points, scale: 2, ceiling: 4096)
            try check(p.blocks <= 34560 && p.width <= 4096 && p.height <= 4096)
            try check(p.width.isMultiple(of: 2) && p.height.isMultiple(of: 2))
        }
        let replies = Replies()
        let session = try WindowSession(output: replies.write)
        let pump = FramePump(session) { error in fatalError("Test encoder failed: \(error)") }
        session.configure = { _ in pump.reset() }
        session.pictureDue = { repeatFrame in
            if repeatFrame { pump.resend() } else { pump.sendIfReady() }
        }
        var selected = 0
        session.choose = { selected += 1 }
        try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.receive(id: 0, message: .ping(10))
        try check(selected == 1 && replies.packets.map(\.kind) == [1, 0x50])
        var size = CGSize(width: 640, height: 384)
        try session.select(bundle: "com.example.test", name: "Test",
                           window: WindowInfo(points: size, title: "First"))
        try check(replies.packets.suffix(3).map(\.kind) == [3, 0x10, 0x20])
        let initial = Pixels(width: 640, height: 384)
        try check(session.pixels == initial)
        pump.accept(try synthetic(initial, luma: 16))
        try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: initial, points: size)
        pump.accept(try synthetic(initial, luma: 60))
        try await replies.waitForPicture(2, key: false, geometry: 1, serial: 0, pixels: initial, points: size)
        try check(!session.ready)
        pump.accept(try synthetic(initial, luma: 90))
        pump.accept(try synthetic(initial, luma: 100))
        try session.receive(id: 1, message: .shown(1, 0))
        try await replies.waitForPicture(3, key: false, geometry: 1, serial: 0, pixels: initial, points: size)
        try session.receive(id: 1, message: .redraw)
        try await replies.waitForPicture(4, key: true, geometry: 1, serial: 0, pixels: initial, points: size)
        try session.receive(id: 1, message: .live(false))
        pump.accept(try synthetic(initial, luma: 120))
        try check(session.pixels == nil && !session.ready)
        try session.receive(id: 1, message: .live(true))
        pump.accept(try synthetic(initial, luma: 130))
        try await replies.waitForPicture(5, key: true, geometry: 1, serial: 0, pixels: initial, points: size)
        try session.receive(id: 1, message: .size(1, 300, 300, 1))
        try await replies.waitForPicture(6, key: false, geometry: 1, serial: 1, pixels: initial, points: size)
        try session.receive(id: 1, message: .shown(6, 0))
        try session.update(WindowInfo(points: size, title: "Renamed"))
        try check(replies.packets.last?.body.suffix(7) == Data("Renamed".utf8))
        size = CGSize(width: 800, height: 480)
        try session.update(WindowInfo(points: size, title: "Renamed"))
        // Simulate failure after encoder setup, then retry with fewer pixels.
        try session.failedEncoding()
        let smaller = Pixels(width: 600, height: 360)
        try check(session.pixels == smaller)
        pump.accept(try synthetic(initial, luma: 145)) // stale desktop size
        pump.accept(try synthetic(smaller, luma: 170))
        try await replies.waitForPicture(7, key: true, geometry: 3, serial: 1, pixels: smaller, points: size)
        try session.receive(id: 1, message: .key(ActorID(cursor: 1, who: 1), 42, 8, 99, true, false, 0, ""))
        try check(replies.packets.last == Host.result(42, 3).packet(id: 1))
        try session.receive(id: 1, message: .close)
        try check(session.peer.ended && replies.packets.suffix(2).map(\.kind) == [0x21, 2])
        print("PASS one-window selection, seven H.264 pictures, credit, pause, redraw, resize, fallback and view-only input")
    }
}
