import Synchronization
import VideoToolbox

func testSliceParser() throws {
    let sps = Data([0x67, 1])
    let pps = Data([0x68, 2])
    let key = try AccessUnit(avc: [1, 9, 2, 0x65, 0, 1, 0x25], prefix: 1) { [sps, pps] }
    let delta = try AccessUnit(avc: [0, 1, 0x41], prefix: 2) { [] }
    let wide = try AccessUnit(avc: [0, 0, 0, 1, 0x41], prefix: 4) { [] }
    guard key.key, key.sliceLengths == [2, 1],
          key.annexB == Data([0,0,0,1,9, 0,0,0,1,0x67,1, 0,0,0,1,0x68,2,
                              0,0,0,1,0x65,0, 0,0,0,1,0x25]),
          !delta.key, delta.sliceLengths == [1], delta.annexB == Data([0,0,0,1,0x41]),
          wide.annexB == delta.annexB else { throw ProbeError("H.264 conversion") }

    let malformed: [[UInt8]] = [[], [0], [1, 6], [2, 0x41], [1, 0x41, 1],
                                [1, 0x81], [1, 0x65], [1, 0x65, 1, 0x41]]
    for sample in malformed {
        guard (try? AccessUnit(avc: sample, prefix: 1) { [sps] }) == nil else {
            throw ProbeError("Accepted malformed AVC")
        }
    }
    print("PASS H.264 Annex B, multiple slices, SPS/PPS, malformed samples")
}

private func measureSlices(lowLatency: Bool, limit: Int?) throws {
    let width = 3200, height = 2000
    let encoder = try Encoder(width: width, height: height, lowLatency: lowLatency, maxSliceBytes: limit)
    var buffer: CVPixelBuffer?
    try requireOK(CVPixelBufferCreate(nil, width, height,
        kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &buffer), "Allocate NV12")
    guard let buffer else { throw ProbeError("No buffer") }
    var counts = [Int]()
    var largest = 0
    let start = now()
    for n in 0..<12 {
        try requireOK(CVPixelBufferLockBaseAddress(buffer, []), "Lock NV12")
        let yPlane = CVPixelBufferGetBaseAddressOfPlane(buffer, 0)!
        let stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0)
        let uvPlane = CVPixelBufferGetBaseAddressOfPlane(buffer, 1)!
        memset(uvPlane, 128, CVPixelBufferGetBytesPerRowOfPlane(buffer, 1) * height / 2)
        // First a small moving bar, then a changing grid with many edges.
        for y in 0..<height {
            let row = yPlane.advanced(by: y * stride)
            if n < 6 {
                memset(row, 16, width)
                memset(row.advanced(by: n * 32), 235, 32)
            } else {
                for x in 0..<(width / 16) {
                    let value = (x * 13 + y / 16 * 7 + n * x) % 220
                    memset(row.advanced(by: x * 16), Int32(16 + value), 16)
                }
            }
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])
        let done = DispatchSemaphore(value: 0)
        let result = Mutex<[Int]?>(nil)
        let delay = start + Double(n) / 60 - now()
        if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        try encoder.submit(buffer, pts: CMTime(value: Int64(n), timescale: 60)) { sample in
            if let sample {
                let parsed = try? AccessUnit(sample: sample).sliceLengths
                if parsed == nil { print("unable to parse sample bytes=\(sample.totalSampleSize)") }
                result.withLock { $0 = parsed }
            } else { result.withLock { $0 = [] } }
            done.signal()
        }
        guard done.wait(timeout: .now() + 3) == .success,
              let sizes = result.withLock({ $0 }) else {
            throw ProbeError("Missing H.264 slices at frame \(n)")
        }
        counts.append(sizes.count)
        largest = max(largest, sizes.max() ?? 0)
    }
    try encoder.finish()
    guard largest > 0 else { throw ProbeError("No slices produced") }
    print("3200x2000 cap=\(limit.map(String.init) ?? "default") largest-NAL=\(largest) " +
          "bar=\(counts.prefix(6)) grid=\(counts.suffix(6))")
}

func probeSlices() throws {
    for lowLatency in [true, false] {
        print("Low latency rate control=\(lowLatency)")
        try measureSlices(lowLatency: lowLatency, limit: nil)
        do {
            try measureSlices(lowLatency: lowLatency, limit: 8192)
        } catch EncoderError.sliceLimitUnsupported {
            print("MaxH264SliceBytes unsupported")
        }
    }
}
