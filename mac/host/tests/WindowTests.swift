import VideoToolbox

func check(_ value: Bool, line: Int = #line) throws {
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

@MainActor final class Replies {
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

// Inject only the exceptional outcomes. Successful retries must encode a
// real synthetic NV12 frame through the regular VideoToolbox path.
private final class Faults: PictureEncoder {
    var outcomes: [EncodeResult]
    let encoder: Encoder
    var lastFrame: CVPixelBuffer?
    init(_ outcomes: [EncodeResult], _ pixels: Pixels) throws {
        self.outcomes = outcomes
        encoder = try Encoder(width: pixels.width, height: pixels.height)
    }

    func encode(_ frame: CVPixelBuffer, pts: CMTime, forceKey: Bool,
                done: @escaping @Sendable (EncodeResult) -> Void) throws {
        lastFrame = frame
        if !outcomes.isEmpty { done(outcomes.removeFirst()); return }
        try encoder.encode(frame, pts: pts, forceKey: forceKey, done: done)
    }
}

@main struct WindowTests {
    @MainActor static func testCatalogue() throws {
        for request in [Viewer.show(true), .open] {
            let replies = Replies()
            let session = try WindowSession(output: replies.write)
            var starts = 0, choices = 0
            session.configure = { if $0 != nil { starts += 1 } }
            session.choose = { choices += 1 }
            try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
            try check(replies.packets.map(\.kind) == [1, 3])
            try check(replies.packets[1].body == Data([1, 2, 0, 0]))
            try session.receive(id: 0, message: .ping(1))
            try check(replies.packets[2] == Host.pong(1).packet())
            try session.receive(id: 2, message: .show(true))
            try session.receive(id: 2, message: .open)
            try check(choices == 0 && starts == 0 && !session.ready && replies.packets.count == 3)
            let id: UInt32 = request == .open ? 1 : 0
            try session.receive(id: id, message: request)
            try session.receive(id: id, message: request)
            try session.receive(id: 0, message: .ping(2))
            try check(replies.packets[3] == Host.pong(2).packet())
            try check(choices == 1 && starts == 0)
            try session.select(bundle: "com.example.test", name: "Test",
                               window: WindowInfo(points: CGSize(width: 640, height: 384), title: "Private"))
            try session.receive(id: 1, message: .show(true))
            try check(starts == 1 && session.ready && replies.packets.count == 6)
            try check(replies.packets[4] == Host.app("com.example.test", "Test", true).packet(id: 1))
            try check(replies.packets.last?.kind == 0x20)
            try check(replies.packets.last?.body.dropFirst(17).first == 10)
            try session.restrictSharing(.locked)
            try check(!session.ready && session.peer.ended && session.pixels == nil)
            try check(replies.packets.suffix(3).map(\.kind) == [3, 0x21, 2])
            try check(replies.packets[6].body == Data([1, 2, 1, 0]))
        }
        try check(ScreenState(nil) == .unknown)
        try check(ScreenState([:]) == .available)
        try check(ScreenState(["CGSSessionScreenIsLocked": "invalid"]) == .unknown)
        try check(ScreenState(["CGSSessionScreenIsLocked": true]) == .locked)
        try check(ScreenState(["CGSSessionScreenIsLocked": false]) == .available)
        for active in [false, true] {
            let replies = Replies()
            let session = try WindowSession(output: replies.write)
            try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
            if active {
                try session.receive(id: 0, message: .show(true))
                try session.select(bundle: "example", name: "test",
                                   window: WindowInfo(points: CGSize(width: 640, height: 384), title: "test"))
            }
            try session.restrictSharing(ScreenState(nil))
            try check(!session.ready && session.peer.ended && session.pixels == nil)
            try check(replies.packets.last?.kind == 2)
            var fields = Fields(replies.packets.last!.body)
            try check(fields.u8() == 3 && fields.string().contains("lock state"))
        }
        print("PASS empty list, deferred picker, immediate heartbeat, single selection and lock/unknown shutdown")
    }

    @MainActor static func testCapacity() async throws {
        let replies = Replies()
        let session = try WindowSession(output: replies.write)
        var retry: (@MainActor () -> Void)?
        var delay = 0, builds = 0
        var available = false
        let pump = FramePump(session, makeEncoder: { pixels in
            builds += 1
            if !available { try requireOK(kVTVideoEncoderNotAvailableNowErr, "Busy") }
            return try Encoder(width: pixels.width, height: pixels.height)
        }, failed: { fatalError("Capacity recovery failed: \($0)") })
        pump.schedule = { ms, callback in
            precondition(retry == nil)
            delay = ms
            retry = callback
        }
        func advance(_ expected: Int) throws {
            try check(delay == expected)
            guard let next = retry else { throw VideoError("No pending retry") }
            retry = nil
            next()
        }
        session.configure = { _ in pump.reset() }
        session.pictureDue = { _ in pump.resend() }
        try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        let points = CGSize(width: 320, height: 200)
        try session.select(bundle: "example", name: "test", window: WindowInfo(points: points, title: "test"))
        let full = Pixels(width: 320, height: 200)
        pump.accept(try synthetic(full, luma: 100))
        for ms in [100, 200, 400, 800, 1600, 2000, 2000] {
            pump.accept(try synthetic(full, luma: 110))
            try advance(ms)
        }
        try check(builds == 8 && !session.ended && session.pixels == full)
        try check(replies.packets.filter { $0.kind == 0x25 }.count == 1)
        available = true
        try advance(2000)
        try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: full, points: points)
        try session.receive(id: 1, message: .live(false))
        try session.receive(id: 1, message: .live(true))
        available = false
        pump.accept(try synthetic(full, luma: 120))
        try session.receive(id: 1, message: .live(false))
        let before = builds
        try advance(100)
        try check(builds == before && retry == nil && session.pixels == nil)
        try session.end()
        print("PASS temporary unavailability backs off without resizing, resumes with keyframe and cancels on pause")
    }

    @MainActor static func testFailures() async throws {
        for mode in ["busy", "drop", "transient", "persistent", "stalled"] {
            let replies = Replies()
            let session = try WindowSession(output: replies.write)
            var builds = 0
            var recovered: Faults?
            let pump = FramePump(session, makeEncoder: { pixels in
                builds += 1
                if mode == "busy" {
                    if builds == 1 { throw VideoError("Simulated encoder unavailable") }
                    let next = try Faults([], pixels)
                    recovered = next
                    return next
                }
                if mode == "drop" { return try Faults([.dropped], pixels) }
                if mode == "stalled" && builds == 1 {
                    return try Faults(Array(repeating: .dropped, count: 150), pixels)
                }
                let fail = builds == 1 || (mode == "persistent" && builds == 2)
                return try Faults(fail ? [.failed] : [], pixels)
            }, failed: { error in fatalError("Recovery failed: \(error)") })
            session.configure = { _ in pump.reset() }
            try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
            try session.receive(id: 0, message: .show(true))
            let points = CGSize(width: 640, height: 384)
            try session.select(bundle: "example", name: "test", window: WindowInfo(points: points, title: "test"))
            let full = Pixels(width: 640, height: 384)
            pump.accept(try synthetic(full, luma: 100))
            if mode == "busy" {
                // Still on the same actor turn as the synchronous failure.
                // Only the scheduled retry should consume the newest image.
                pump.accept(try synthetic(full, luma: 110))
                pump.sendIfReady()
                let latest = try synthetic(full, luma: 120)
                pump.accept(latest)
                try check(builds == 1 && replies.pictures.isEmpty)
                try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: full, points: points)
                try check(builds == 2 && recovered?.lastFrame === latest)
            } else if mode == "persistent" {
                for _ in 0..<200 where session.pixels == full { try await Task.sleep(for: .milliseconds(10)) }
                let small = Pixels(width: 480, height: 288)
                try check(session.pixels == small && builds == 2)
                try check(replies.packets.filter { $0.kind == 0x25 }.count == 1)
                pump.accept(try synthetic(small, luma: 120))
                try await replies.waitForPicture(1, key: true, geometry: 2, serial: 0, pixels: small, points: points)
                let larger = CGSize(width: 2000, height: 1200)
                try session.update(WindowInfo(points: larger, title: "test"))
                try check(session.pixels == Pixels(width: 2000, height: 1200))
            } else {
                if mode == "stalled" {
                    for _ in 0..<450 where builds == 1 { try await Task.sleep(for: .milliseconds(10)) }
                }
                try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: full, points: points)
                try check(builds == (mode == "drop" ? 1 : 2))
                try check(!replies.packets.contains { $0.kind == 0x25 })
            }
            try session.end()
        }
        print("PASS busy retry keeps latest, single and sustained drops, transient and persistent errors, full-size recovery on resize")
    }

    @MainActor static func main() async throws {
        if CommandLine.arguments.dropFirst().first == "--edges" {
            try await testAppearance(writeVideo: true)
            return
        }
        try await testAppearance(writeVideo: false)
        try testCatalogue()
        try await testCapacity()
        try await testFailures()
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
        try check(selected == 1 && replies.packets.map(\.kind) == [1, 3, 0x50])
        var size = CGSize(width: 640, height: 384)
        try session.select(bundle: "com.example.test", name: "Test",
                           window: WindowInfo(points: size, title: "First"))
        try check(replies.packets.suffix(2).map(\.kind) == [0x10, 0x20])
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
        // An encode submitted just before the hold may finish later.
        // Resume from a new reference picture without resetting credit.
        pump.accept(try synthetic(smaller, luma: 180))
        session.hold()
        pump.accept(try synthetic(smaller, luma: 190))
        try check(!session.ready && session.needsKey)
        try session.resume()
        try await replies.waitForPicture(8, key: true, geometry: 3, serial: 1, pixels: smaller, points: size)
        try check(!session.ready)
        session.hold()
        try session.resume()
        try session.receive(id: 1, message: .shown(8, 0))
        try await replies.waitForPicture(9, key: true, geometry: 3, serial: 1, pixels: smaller, points: size)
        print("PASS H.264 resumes with a key picture after an in-flight encode and on a still window at full credit")
        try session.receive(id: 1, message: .key(ActorID(cursor: 1, who: 1), 42, 8, 99, true, false, 0, ""))
        try check(replies.packets.last == Host.result(42, 3).packet(id: 1))
        try session.receive(id: 1, message: .close)
        try check(session.peer.ended && replies.packets.suffix(2).map(\.kind) == [0x21, 2])
        print("PASS one-window selection, nine H.264 pictures, credit, pause, redraw, resize, fallback and view-only input")
    }
}
