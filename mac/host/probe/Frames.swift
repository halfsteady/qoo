import VideoToolbox

// White/black guards at both ends locate 32 data columns even when the
// captured window doesn't fill the output buffer. The second word must be
// the inverse of the first. Capture also checks the counter against a draw.
enum Marker {
    static let columns = 36

    static func white(_ column: Int, _ counter: Int) -> Bool {
        if column == 0 || column == columns - 1 { return true }
        if column == 1 || column == columns - 2 { return false }
        let bit = counter & (1 << ((column - 2) % 16)) != 0
        return column < 18 ? bit : !bit
    }

    enum Scan: Equatable {
        case counter(Int), wrongFormat, lockFailed, noPlane, noBars, unclear, mismatch
    }

    static func read(_ frame: CVPixelBuffer, sample: ((Int, Int, Int, Int) -> Void)? = nil) -> Scan {
        guard CVPixelBufferGetPixelFormatType(frame) == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        else { return .wrongFormat }
        guard CVPixelBufferLockBaseAddress(frame, .readOnly) == kCVReturnSuccess else { return .lockFailed }
        defer { CVPixelBufferUnlockBaseAddress(frame, .readOnly) }
        guard let plane = CVPixelBufferGetBaseAddressOfPlane(frame, 0) else { return .noPlane }
        let height = CVPixelBufferGetHeightOfPlane(frame, 0)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(frame, 0)
        let width = CVPixelBufferGetWidthOfPlane(frame, 0)
        // Coarse luma variation is diagnostic only. A change in this grid
        // cannot establish which draw was captured or measure latency.
        if let sample {
            var low = 255, high = 0, total = 0, signature = Hasher()
            for y in 0..<9 {
                let line = plane.advanced(by: ((2 * y + 1) * height / 18) * stride)
                for x in 0..<64 {
                    let luma = Int(line.load(fromByteOffset: (2 * x + 1) * width / 128, as: UInt8.self))
                    low = min(low, luma)
                    high = max(high, luma)
                    total += luma
                    signature.combine(luma)
                }
            }
            sample(low, high, total / (9 * 64), signature.finalize())
        }
        func scanRow(_ y: Int) -> Scan {
            scan(UnsafeRawBufferPointer(start: plane.advanced(by: y * stride), count: width))
        }
        let middle = scanRow(height / 2)
        if case .counter = middle { return middle }
        // An unscaled window in a larger surface can lie entirely above
        // the middle row. The fixture's strip is 80 points high.
        for y in Swift.stride(from: 0, to: height, by: 16) where y != height / 2 {
            let candidate = scanRow(y)
            if case .counter = candidate { return candidate }
        }
        return middle
    }

    static func scan(_ row: UnsafeRawBufferPointer) -> Scan {
        guard let first = row.firstIndex(where: { $0 > 180 }),
              let last = row.lastIndex(where: { $0 > 180 }),
              last - first + 1 >= columns * 2 else { return .noBars }
        let width = last - first + 1
        var bits = 0
        for index in 0..<columns {
            let x = first + (2 * index + 1) * width / (2 * columns)
            let luma = row[x]
            guard luma <= 70 || luma > 180 else { return .unclear }
            if index < 2 || index >= columns - 2 {
                guard (luma > 180) == white(index, 0) else { return .noBars }
            } else if luma > 180 {
                bits |= 1 << (index - 2)
            }
        }
        let value = bits & 65535
        return value ^ (bits >> 16) == 65535 ? .counter(value) : .mismatch
    }
}

func now() -> Double { ProcessInfo.processInfo.systemUptime }

typealias ProbeError = VideoError

private func testOffCenterMarker() throws {
    var frame: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, 1884, 1240,
        kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &frame), "Allocate padded frame")
    guard let frame else { throw ProbeError("No padded frame") }
    try requireOK(CVPixelBufferLockBaseAddress(frame, []), "Lock padded frame")
    let plane = CVPixelBufferGetBaseAddressOfPlane(frame, 0)!
    let stride = CVPixelBufferGetBytesPerRowOfPlane(frame, 0)
    memset(plane, 16, stride * 1240)
    for y in 0..<620 {
        let line = plane.advanced(by: y * stride)
        memset(line, 60, 942)
        if (270..<350).contains(y) {
            for x in 0..<754 {
                let value: UInt8 = Marker.white(x * Marker.columns / 754, 217) ? 235 : 16
                line.storeBytes(of: value, toByteOffset: x + 94, as: UInt8.self)
            }
        }
    }
    CVPixelBufferUnlockBaseAddress(frame, [])
    guard Marker.read(frame) == .counter(217) else { throw ProbeError("Top-left marker") }
    print("PASS 942×620 window in the top-left quarter of 1884×1240")
}

func percentile(_ times: [Double], _ p: Double) -> String {
    guard !times.isEmpty else { return "-" }
    let index = Int(ceil(Double(times.count) * p)) - 1
    return String(format: "%.2f", times.sorted()[index] * 1000)
}

// Purely synthetic. No WindowServer, permissions, clipboard or saved frames.
func testFrames(encode: Bool) throws {
    let width = 1920, height = 1200
    var buffer: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, width, height,
        kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &buffer), "Allocate NV12")
    guard let buffer else { throw ProbeError("No buffer") }
    let encoder = try encode ? Encoder(width: width, height: height) : nil
    var times = [Double]()
    let cases = encode ? Array(-1..<60) : Array(-1..<256) + [256, 4096, 32768, 65535]
    for n in cases {
        try requireOK(CVPixelBufferLockBaseAddress(buffer, []), "Lock NV12")
        let stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0)
        let plane = CVPixelBufferGetBaseAddressOfPlane(buffer, 0)!
        let chroma = CVPixelBufferGetBaseAddressOfPlane(buffer, 1)!
        memset(chroma, 128, CVPixelBufferGetBytesPerRowOfPlane(buffer, 1) * height / 2)
        for i in 0..<Marker.columns {
            let value: Int32 = n >= 0 && Marker.white(i, n) ? 235 : 16
            let begin = i * width / Marker.columns
            let end = (i + 1) * width / Marker.columns
            memset(plane.advanced(by: begin), value, end - begin)
        }
        for y in 1..<height {
            memcpy(plane.advanced(by: stride * y), plane, width)
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])
        guard Marker.read(buffer) == (n < 0 ? .noBars : .counter(n)) else { throw ProbeError("Marker \(n)") }
        guard n >= 0, let encoder else { continue }
        let done = DispatchSemaphore(value: 0)
        let start = now()
        try encoder.submit(buffer, pts: CMTime(value: Int64(n), timescale: 60)) { sample in
            if sample != nil { done.signal() }
        }
        guard done.wait(timeout: .now() + 3) == .success else {
            throw ProbeError("No encoded sample for frame \(n)")
        }
        times.append(now() - start)
    }
    try encoder?.finish()
    guard percentile([], 0.5) == "-", percentile([0.002, 0.001], 0.5) == "1.00",
          percentile([0.003, 0.002, 0.001], 0.95) == "3.00" else {
        throw ProbeError("Percentiles")
    }
    if encode {
        print("synthetic NV12 \(width)x\(height) H.264 n=\(times.count) encode-ms " +
              "p50=\(percentile(times, 0.5)) p95=\(percentile(times, 0.95))")
    } else {
        try testOffCenterMarker()
        // Exercise an offset 1x window in a larger output and a scaled strip
        // with uneven column widths. One corrupted data cell must be refused.
        for (start, span) in [(471, 942), (190, 1505), (0, 1884)] {
            var row = [UInt8](repeating: 60, count: 1884)
            for x in 0..<span {
                row[start + x] = Marker.white(x * Marker.columns / span, 217) ? 235 : 16
            }
            guard row.withUnsafeBytes(Marker.scan) == .counter(217) else { throw ProbeError("Padded marker") }
            row[start + 5 * span / (2 * Marker.columns)] = 16
            guard row.withUnsafeBytes(Marker.scan) == .mismatch else { throw ProbeError("Corrupt marker") }
        }
        print("PASS padded, scaled and corrupt marker strips")
        print("PASS blank frame, 260 markers and latency percentiles")
    }
}
