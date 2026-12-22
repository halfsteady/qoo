import VideoToolbox

// One-pixel lines and four transparent circular corners. Leave CoreVideo
// free to choose row alignment so copying width * height * 4 would fail.
private func pattern(_ size: Pixels, radius: Int = 12, colors: Bool = false) throws -> CVPixelBuffer {
    var buffer: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, size.width, size.height, kCVPixelFormatType_32BGRA,
                                      nil, &buffer), "Create pattern")
    guard let buffer else { throw VideoError("No BGRA frame") }
    let srgb = CGColorSpace(name: CGColorSpace.sRGB)!
    CVBufferSetAttachment(buffer, kCVImageBufferCGColorSpaceKey, srgb, .shouldPropagate)
    let patches: [UInt32] = [0xffff0000, 0xff00ff00, 0xff0000ff, 0xffffff00, 0xffc68666, 0xff808080]
    try requireOK(CVPixelBufferLockBaseAddress(buffer, []), "Lock pattern")
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    let base = CVPixelBufferGetBaseAddress(buffer)!
    let w = size.width, h = size.height
    for y in 0..<h {
        let row = (base + y * CVPixelBufferGetBytesPerRow(buffer)).assumingMemoryBound(to: UInt32.self)
        for x in 0..<w {
            if colors {
                row[x] = patches[(y * 2 / h) * 3 + x * 3 / w]
                continue
            }
            let u = min(x, w - 1 - x), v = min(y, h - 1 - y)
            if radius > 0 && u < 24 && v < 24 {
                let dx = max(0, Double(radius - u) - 0.5)
                let dy = max(0, Double(radius - v) - 0.5)
                let alpha = min(1, max(0, Double(radius) + 0.5 - hypot(dx, dy)))
                row[x] = UInt32((255 * alpha).rounded()) * 0x01010101
                continue
            }
            let white = (x % 2 == 0 && (40..<70).contains(y)) || x == w - 1 || y == h - 1
            row[x] = white ? 0xffffffff : 0xff000000
        }
    }
    return buffer
}

// Same six sRGB patches after the video-range BT.709 matrix. Each
// 128×128 tile is aligned to chroma samples in the interleaved UV plane.
private func videoRangePatches() throws -> CVPixelBuffer {
    var buffer: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, 384, 256, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                      nil, &buffer), "Create NV12 patches")
    guard let buffer else { throw VideoError("No NV12 frame") }
    let patches: [(UInt8, UInt8, UInt8)] = [(63, 102, 240), (173, 42, 26), (32, 240, 118),
                                          (219, 16, 138), (141, 108, 157), (126, 128, 128)]
    CVBufferSetAttachment(buffer, kCVImageBufferColorPrimariesKey,
                          kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
    CVBufferSetAttachment(buffer, kCVImageBufferYCbCrMatrixKey,
                          kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
    CVBufferSetAttachment(buffer, kCVImageBufferTransferFunctionKey,
                          kCVImageBufferTransferFunction_sRGB, .shouldPropagate)
    try requireOK(CVPixelBufferLockBaseAddress(buffer, []), "Lock NV12 patches")
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    for plane in 0...1 {
        let base = CVPixelBufferGetBaseAddressOfPlane(buffer, plane)!
        for y in 0..<CVPixelBufferGetHeightOfPlane(buffer, plane) {
            let row = (base + y * CVPixelBufferGetBytesPerRowOfPlane(buffer, plane)).assumingMemoryBound(to: UInt8.self)
            for x in 0..<384 {
                let p = patches[y / (128 >> plane) * 3 + x / 128]
                row[x] = plane == 0 ? p.0 : (x.isMultiple(of: 2) ? p.1 : p.2)
            }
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
        for (width, height, factor, w, h) in [(1000, 700, Float(1.1), 1100, 770),
                                              (999, 750, Float(4.0 / 3), 1332, 1000),
                                              (999, 750, Float(1.3333), 1332, 1000)] {
            let layout = PictureLayout(CGSize(width: width, height: height), scale: CGFloat(factor), ceiling: 4096)
            try check(layout.source == Pixels(width: w, height: h) && layout.coded == layout.source)
        }
        for window in [CGSize(width: 5001, height: 1499), CGSize(width: 3001, height: 3001),
                       CGSize(width: 1, height: 200)] {
            let limited = PictureLayout(window, scale: 1, ceiling: 4096)
            try check(limited.source == limited.coded && limited.points == window)
            try check(limited.coded.blocks <= 34560 && limited.coded.width <= 4096)
        }
        let frame = try pattern(odd.source)
        guard let corner = WindowPixels.corner(frame, points: size) else { throw VideoError("Missing corner") }
        try check(corner == 13)
        try check(WindowPixels.corner(try pattern(odd.source, radius: 0), points: size) == 0)
        let replies = Replies()
        let session = try WindowSession(output: replies.write)
        let pump = FramePump(session) { fatalError("BGRA encode failed \($0)") }
        var configurations = 0
        session.configure = { _ in pump.reset(); configurations += 1 }
        session.pictureDue = { if $0 { pump.resend() } else { pump.sendIfReady() } }
        try session.receive(id: 0, message: .hello(0, "test", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.select(bundle: "test", name: "Test", window: WindowInfo(points: size, title: ""))
        try session.measuredCorner(corner)
        let uncertain = try pattern(odd.source)
        try requireOK(CVPixelBufferLockBaseAddress(uncertain, []), "Change one corner")
        CVPixelBufferGetBaseAddress(uncertain)?.storeBytes(of: UInt32.max, as: UInt32.self)
        CVPixelBufferUnlockBaseAddress(uncertain, [])
        let ambiguous = WindowPixels.corner(uncertain, points: size)
        try check(ambiguous == nil)
        try session.measuredCorner(ambiguous)
        try check(session.corner == corner)
        let description = WindowInfo(points: size, title: "").description(geometry: 1, corner: corner)
        try check(replies.packets.last == Host.window(description).packet(id: 1))
        pump.accept(frame)
        try await replies.waitForPicture(1, key: true, geometry: 1, serial: 0, pixels: odd.coded, points: odd.points)
        if writeVideo {
            func emit(_ name: String, _ packet: Packet, _ pixels: Pixels) {
                let data = packet.body.dropFirst(34).base64EncodedString()
                print("\(name) \(pixels.width) \(pixels.height) 1 \(data)")
            }
            emit("edges", replies.pictures[0], odd.coded)
            for (index, width) in [384, 383].enumerated() {
                let window = CGSize(width: width, height: width - 128)
                try session.receive(id: 1, message: .shown(UInt32(index + 1), 0))
                try session.update(WindowInfo(points: window, title: ""))
                let layout = PictureLayout(window, scale: 1, ceiling: 4096)
                pump.accept(try pattern(layout.source, colors: true))
                try await replies.waitForPicture(index + 2, key: true, geometry: UInt32(index + 2),
                                                 serial: 0, pixels: layout.coded, points: layout.points)
                emit(index == 0 ? "colors" : "padded", replies.pictures[index + 1], layout.coded)
            }
            try session.receive(id: 1, message: .shown(3, 0))
            try session.update(WindowInfo(points: CGSize(width: 384, height: 256), title: ""))
            try session.useVideoRange()
            let nv12 = Pixels(width: 384, height: 256)
            pump.accept(try videoRangePatches())
            try await replies.waitForPicture(4, key: true, geometry: 5, serial: 0, pixels: nv12,
                                             points: CGSize(width: 384, height: 256))
            emit("nv12", replies.pictures[3], nv12)
            return
        }

        let last = CGSize(width: 801, height: 600)
        try session.update(WindowInfo(points: last, title: ""))
        let final = PictureLayout(last, scale: 1, ceiling: 4096)
        try check(configurations == 2 && session.layout == final)
        pump.accept(frame) // old size
        pump.accept(try pattern(final.source))
        try await replies.waitForPicture(2, key: true, geometry: 2, serial: 0, pixels: final.coded, points: final.points)
        try check(!session.ready)
        try session.useVideoRange()
        try check(session.layout?.source == Pixels(width: 800, height: 600) && session.layout?.points == last)
        try session.end()
        print("PASS exact odd and fractional sizes, alpha corners, resize keyframes, credit and fallback")
    }
}
