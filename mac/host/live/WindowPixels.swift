import CoreVideo
import Foundation

// The encoder can read even BGRA captures directly. Odd ones need a
// writable surface. Never write into a buffer owned by ScreenCaptureKit.
final class WindowPixels {
    private var pool: CVPixelBufferPool?
    private var size: Pixels?

    func prepare(_ frame: CVPixelBuffer, layout: PictureLayout) throws -> CVPixelBuffer {
        let source = layout.source, coded = layout.coded
        guard CVPixelBufferGetWidth(frame) == source.width,
              CVPixelBufferGetHeight(frame) == source.height else { throw VideoError("Wrong capture size") }
        if source == coded { return frame }
        guard CVPixelBufferGetPixelFormatType(frame) == kCVPixelFormatType_32BGRA else {
            throw VideoError("Expected BGRA for spare edges")
        }
        if size != coded {
            let attrs: [CFString: Any] = [
                kCVPixelBufferWidthKey: coded.width, kCVPixelBufferHeightKey: coded.height,
                kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_32BGRA,
                kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary
            ]
            var next: CVPixelBufferPool?
            try requireOK(CVPixelBufferPoolCreate(nil, nil, attrs as CFDictionary, &next), "Create edge pool")
            pool = next
            size = coded
        }
        guard let pool else { throw VideoError("No edge pool") }
        var output: CVPixelBuffer?
        try requireOK(CVPixelBufferPoolCreatePixelBuffer(nil, pool, &output), "Allocate even frame")
        guard let output else { throw VideoError("No even frame") }
        try requireOK(CVPixelBufferLockBaseAddress(frame, .readOnly), "Read capture")
        defer { CVPixelBufferUnlockBaseAddress(frame, .readOnly) }
        try requireOK(CVPixelBufferLockBaseAddress(output, []), "Write even frame")
        defer { CVPixelBufferUnlockBaseAddress(output, []) }
        guard let src = CVPixelBufferGetBaseAddress(frame), let dst = CVPixelBufferGetBaseAddress(output)
        else { throw VideoError("Missing BGRA data") }
        let step = CVPixelBufferGetBytesPerRow(frame), stride = CVPixelBufferGetBytesPerRow(output)
        let bytes = source.width * 4
        for y in 0..<coded.height {
            let row = dst + y * stride
            memcpy(row, src + min(y, source.height - 1) * step, bytes)
            if source.width < coded.width { memcpy(row + bytes, row + bytes - 4, 4) }
        }
        CVBufferPropagateAttachments(frame, output)
        return output
    }

    // A circular corner reaches the diagonal at r * (1 - 1/sqrt(2)).
    // Four opaque corners are square. Insufficient or conflicting evidence
    // leaves the last estimate in force. Only alpha enters the estimate.
    static func corner(_ frame: CVPixelBuffer, points: CGSize) -> Float? {
        guard CVPixelBufferGetPixelFormatType(frame) == kCVPixelFormatType_32BGRA,
              CVPixelBufferLockBaseAddress(frame, .readOnly) == kCVReturnSuccess else { return nil }
        defer { CVPixelBufferUnlockBaseAddress(frame, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(frame) else { return nil }
        let w = CVPixelBufferGetWidth(frame), h = CVPixelBufferGetHeight(frame)
        let stride = CVPixelBufferGetBytesPerRow(frame)
        let scale = min(CGFloat(w) / points.width, CGFloat(h) / points.height)
        let diagonal = (1 - sqrt(0.5)) * scale
        let limit = min(min(w, h) / 2, Int(ceil(64 * diagonal)) + 1)
        guard limit > 1 else { return nil }
        var radii = [CGFloat]()
        for side in 0..<4 {
            var previous: CGFloat = 0
            for i in 0..<limit {
                let x = side & 1 == 0 ? i : w - 1 - i
                let y = side & 2 == 0 ? i : h - 1 - i
                let a = CGFloat(base.load(fromByteOffset: y * stride + x * 4 + 3, as: UInt8.self))
                if a >= 128 {
                    if i == 0 { radii.append(0); break }
                    let at = CGFloat(i) - 0.5 + (127.5 - previous) / (a - previous)
                    radii.append(at / diagonal)
                    break
                }
                previous = a
            }
        }
        guard radii.count == 4, let low = radii.min(), let high = radii.max() else { return nil }
        if high == 0 { return 0 }
        guard low > 0, high - low <= max(2, 2 / scale), high <= min(64, min(points.width, points.height) / 2)
        else { return nil }
        return Float(ceil(radii.reduce(0, +) / 4))
    }
}
