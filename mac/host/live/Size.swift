import Foundation

// The wire's point size stays independent of the encoder's pixel budget.
struct Pixels: Equatable {
    let width, height: Int
    var blocks: Int { ((width + 15) / 16) * ((height + 15) / 16) }

    static func fit(_ points: CGSize, scale: CGFloat, ceiling: Int) -> Pixels {
        let factor = min(scale, CGFloat(ceiling) / max(points.width, points.height))
        func even(_ side: CGFloat) -> Int { max(16, Int(side * factor) / 2 * 2) }
        var result = Pixels(width: even(points.width), height: even(points.height))
        // Empirical low-latency H.264 limit on the first Mac tested.
        // Shrink in whole macroblock steps if rounding crosses the bound.
        while result.blocks > 34_560 {
            let long = max(result.width, result.height)
            let next = CGFloat((long - 1) / 16 * 16) / max(points.width, points.height)
            result = Pixels(width: max(16, Int(points.width * next) / 2 * 2),
                            height: max(16, Int(points.height * next) / 2 * 2))
        }
        return result
    }

    var smallerCeiling: Int? {
        let side = max(width, height)
        return side <= 256 ? nil : max(256, side * 3 / 4)
    }
}

// Single-window capture fills the entire output. Ask for whole BGRA
// pixels and extend only the last row and column for the H.264 encoder.
struct PictureLayout: Equatable {
    let source, coded: Pixels
    let points: CGSize

    init(_ window: CGSize, scale: CGFloat, ceiling: Int, pad: Bool = true) {
        let w = Int(ceil(window.width * scale)), h = Int(ceil(window.height * scale))
        let even = Pixels(width: w + w % 2, height: h + h % 2)
        let covered = CGSize(width: CGFloat(even.width) / scale, height: CGFloat(even.height) / scale)
        if pad, min(w, h) >= 16, max(even.width, even.height) <= ceiling,
           even.blocks <= 34_560, max(covered.width, covered.height) <= 32768 {
            source = Pixels(width: w, height: h)
            coded = even
            points = covered
        } else {
            // At the encoder limits the viewer must stretch the image anyway.
            coded = Pixels.fit(window, scale: scale, ceiling: ceiling)
            source = coded
            points = window
        }
    }

    // During a drag the old stream still has its original spare edges.
    func stretched(to window: CGSize) -> CGSize {
        CGSize(width: min(32768, window.width * CGFloat(coded.width) / CGFloat(source.width)),
               height: min(32768, window.height * CGFloat(coded.height) / CGFloat(source.height)))
    }
}

struct WindowInfo: Equatable {
    let points: CGSize
    let title: String

    var valid: Bool {
        (1...32768).contains(points.width) && (1...32768).contains(points.height)
    }

    func description(geometry: UInt32, corner: Float = 0) -> WindowDescription {
        let w = Float(points.width), h = Float(points.height)
        // View only. Closing detaches the viewer. The Mac controls the size.
        return WindowDescription(app: 1, instance: 1, geometry: geometry, parent: 0,
                                 role: 0, capabilities: 2, x: 0, y: 0, width: w, height: h,
                                 minWidth: w, minHeight: h, maxWidth: w, maxHeight: h,
                                 corner: min(corner, min(w, h) / 2), title: title)
    }
}
