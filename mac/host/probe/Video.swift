import Synchronization
import VideoToolbox

// Four small pictures for decoder interoperability checks. Each output line
// carries a complete access unit so the test needs no network or display.
func generateVideo(_ emit: (String, Int, Int, AccessUnit) throws -> Void) throws {
    for (width, height) in [(320, 192), (384, 224)] {
        let encoder = try Encoder(width: width, height: height)
        let cases = width == 320 ? ["first", "delta", "redraw"] : ["resize"]
        for (n, name) in cases.enumerated() {
            var pixelBuffer: CVPixelBuffer?
            try requireOK(CVPixelBufferCreate(nil, width, height,
                kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &pixelBuffer), "Allocate NV12")
            guard let frame = pixelBuffer else { throw ProbeError("No test frame") }
            try requireOK(CVPixelBufferLockBaseAddress(frame, []), "Lock NV12")
            let luma = CVPixelBufferGetBaseAddressOfPlane(frame, 0)!
            let stride = CVPixelBufferGetBytesPerRowOfPlane(frame, 0)
            let chroma = CVPixelBufferGetBaseAddressOfPlane(frame, 1)!
            memset(chroma, 128, CVPixelBufferGetBytesPerRowOfPlane(frame, 1) * height / 2)
            memset(luma, 16, stride * height)
            for y in 0..<height {
                // REDRAW resends unchanged content as an independent picture.
                let x = n == 0 ? 32 : 64
                memset(luma.advanced(by: stride * y + x), 235, 32)
            }
            CVPixelBufferUnlockBaseAddress(frame, [])

            let done = DispatchSemaphore(value: 0)
            let result = Mutex<AccessUnit?>(nil)
            try encoder.submit(frame, pts: CMTime(value: Int64(n), timescale: 60),
                               forceKey: name == "redraw") { sample in
                defer { done.signal() }
                guard let sample else { return }
                result.withLock { $0 = try? AccessUnit(sample: sample) }
            }
            guard done.wait(timeout: .now() + 3) == .success,
                  let unit = result.withLock({ $0 }), name == "delta" || unit.key else {
                throw ProbeError("No usable picture for \(name)")
            }
            try emit(name, width, height, unit)
        }
        try encoder.finish()
    }
}

func emitVideo() throws {
    try generateVideo { name, width, height, unit in
        print(name, width, height, unit.key ? 1 : 0, unit.annexB.base64EncodedString())
    }
}
