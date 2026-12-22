import VideoToolbox

// One-pixel lines and four transparent circular corners. Leave CoreVideo
// free to choose row alignment so copying width * height * 4 would fail.
private func pattern(_ size: Pixels, radius: Int = 12) throws -> CVPixelBuffer {
    var buffer: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, size.width, size.height, kCVPixelFormatType_32BGRA,
                                      nil, &buffer), "Create pattern")
    guard let buffer else { throw VideoError("No BGRA frame") }
    try requireOK(CVPixelBufferLockBaseAddress(buffer, []), "Lock pattern")
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    let base = CVPixelBufferGetBaseAddress(buffer)!
    let w = size.width, h = size.height
    for y in 0..<h {
        let row = (base + y * CVPixelBufferGetBytesPerRow(buffer)).assumingMemoryBound(to: UInt32.self)
        for x in 0..<w {
            let dx = max(0, radius - min(x, w - 1 - x))
            let dy = max(0, radius - min(y, h - 1 - y))
            let outside = dx * dx + dy * dy > radius * radius
            let white = (x % 2 == 0 && (40..<70).contains(y)) || x == w - 1 || y == h - 1
            row[x] = outside ? 0 : (white ? 0xffffffff : 0xff000000)
        }
    }
    return buffer
}

extension WindowTests {
    @MainActor static func testAppearance(writeVideo: Bool) async throws {
        let size = CGSize(width: 603, height: 505)
        let odd = PictureLayout(size, scale: 1, ceiling: 4096)
        try check(odd.source == Pixels(width: 603, height: 505))
        try check(odd.coded == Pixels(width: 604, height: 506))
        try check(odd.points == CGSize(width: 604, height: 506))
        let fractional = PictureLayout(CGSize(width: 401, height: 301), scale: 1.5, ceiling: 4096)
        try check(fractional.source == Pixels(width: 602, height: 452))
        try check(abs(fractional.points.width * 1.5 - 602) < 0.001)
        for window in [CGSize(width: 5001, height: 1499), CGSize(width: 3001, height: 3001),
                       CGSize(width: 1, height: 200)] {
            let limited = PictureLayout(window, scale: 1, ceiling: 4096)
            try check(limited.source == limited.coded && limited.points == window)
            try check(limited.coded.blocks <= 34560 && limited.coded.width <= 4096)
        }
        let frame = try pattern(odd.source)
        let corner = WindowPixels.corner(frame, points: size)
        try check((11...15).contains(corner))
        try check(WindowPixels.corner(try pattern(odd.source, radius: 0), points: size) == 0)
        let replies = Replies()
        let session = try WindowSession(output: replies.write)
        let pump = FramePump(session) { fatalError("BGRA encode failed \($0)") }
        var configurations = 0
        session.configure = { _ in pump.reset(); configurations += 1 }
        session.invalidateFrame = pump.invalidateFrame
        session.pictureDue = { if $0 { pump.resend() } else { pump.sendIfReady() } }
        try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.select(bundle: "test", name: "Test", window: WindowInfo(points: size, title: ""))
        try session.measuredCorner(corner)
        let description = WindowInfo(points: size, title: "").description(geometry: 1, corner: corner)
        try check(replies.packets.last == Host.window(description).packet(id: 1))
        pump.accept(frame)
        try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: odd.coded, points: odd.points)
        if writeVideo {
            try FileHandle.standardOutput.write(contentsOf: replies.pictures[0].body.dropFirst(34))
            return
        }

        session.deferResize = true
        let next = CGSize(width: 740, height: 620)
        try session.update(WindowInfo(points: next, title: ""))
        try check(configurations == 1 && session.layout == odd)
        try session.receive(id: 1, message: .redraw)
        try check(replies.pictures.count == 1)
        pump.accept(frame)
        try await replies.waitForPicture(2, key: true, geometry: 2, serial: 0,
                                         pixels: odd.coded, points: odd.stretched(to: next))
        let last = CGSize(width: 801, height: 600)
        try session.update(WindowInfo(points: last, title: ""))
        pump.accept(frame)
        try await replies.waitForPicture(3, key: true, geometry: 3, serial: 0,
                                         pixels: odd.coded, points: odd.stretched(to: last))
        guard let deadline = session.resizeDeadline else { throw VideoError("Missing resize deadline") }
        session.settleResize(now: deadline - 0.01)
        try check(configurations == 1 && !session.ready)
        session.settleResize(now: deadline)
        let final = PictureLayout(last, scale: 1, ceiling: 4096)
        try check(configurations == 2 && session.layout == final && !session.ready)
        pump.accept(frame) // previous source must not replace the new one
        try session.receive(id: 1, message: .shown(3, 0))
        pump.accept(try pattern(final.source))
        try await replies.waitForPicture(4, key: true, geometry: 3, serial: 0, pixels: final.coded, points: final.points)
        try session.useVideoRange()
        try check(session.layout?.source == Pixels(width: 800, height: 600) && session.layout?.points == last)
        try session.end()
        print("PASS odd sizes, alpha corners, resize keyframes, outstanding credit, final sharp size and fallback")
    }
}
