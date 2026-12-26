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
        // A wire Float such as 1.1 can put an integral edge a fraction
        // of a thousandth of a pixel above the intended integer.
        func side(_ value: CGFloat) -> Int { Int(ceil(value * scale - 0.001)) }
        let w = side(window.width), h = side(window.height)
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
}

struct WindowRoute: Equatable {
    let app, instance, parent: UInt32
    let role: UInt8
    let viewOnly: Bool
}

struct WindowInfo: Equatable {
    let points: CGSize
    let title: String
    var offset: CGPoint = .zero

    var valid: Bool {
        (1...32768).contains(points.width) && (1...32768).contains(points.height)
    }

    func description(geometry: UInt32, corner: Float = 0, route: WindowRoute? = nil) -> WindowDescription {
        let w = Float(points.width), h = Float(points.height)
        // Bit 8 describes permanent limits, independent of current consent.
        // The picker also lets Close detach just the viewer.
        let capabilities: UInt8 = route.map { $0.viewOnly ? 8 : 0 } ?? 10
        return WindowDescription(app: route?.app ?? 1, instance: route?.instance ?? 1,
                                 geometry: geometry, parent: route?.parent ?? 0,
                                 role: route?.role ?? 0, capabilities: capabilities,
                                 x: Float(offset.x), y: Float(offset.y), width: w, height: h,
                                 minWidth: w, minHeight: h, maxWidth: w, maxHeight: h,
                                 corner: min(corner, min(w, h) / 2), title: title)
    }
}
