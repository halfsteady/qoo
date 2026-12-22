import Foundation

enum ScreenState {
    case available, locked, unknown

    init(_ dictionary: [String: Any]?) {
        guard let dictionary else { self = .unknown; return }
        if let flag = dictionary["CGSSessionScreenIsLocked"] {
            guard let locked = flag as? Bool else { self = .unknown; return }
            self = locked ? .locked : .available
        } else {
            self = .available
        }
    }
}

// One local choice per connection. All state changes, including encoder
// completions, are serialized on the main queue.
@MainActor final class WindowSession {
    let peer: Connection
    var choose: (() -> Void)?
    var configure: ((Pixels?) -> Void)?
    var pictureDue: ((Bool) -> Void)?
    var invalidateFrame: (() -> Void)?
    var onPicture: (() -> Void)?
    var onResize: (() -> Void)?
    var deferResize = false
    private(set) var resizeDeadline: TimeInterval?
    private(set) var useBGRA = true
    private(set) var corner: Float = 0
    private var wantsWindow = false
    private var info: WindowInfo?
    private var scale: CGFloat = 1
    private var ceiling = 4096
    private var window: UInt32 = 0
    private var serial: UInt32 = 0
    private var geometry: UInt32 = 0
    private var credit = PictureCredit()
    private(set) var lastPing = ProcessInfo.processInfo.systemUptime
    private(set) var layout: PictureLayout?
    var pixels: Pixels? { layout?.coded }
    var points: CGSize? { info?.points }
    private(set) var generation: UInt64 = 0
    var ready: Bool { pixels != nil && credit.available && !peer.ended }
    var needsKey: Bool { credit.needsKey }

    init(output: @escaping (Data) throws -> Void) throws {
        peer = try Connection(output: output)
    }

    func select(bundle: String, name: String, window: WindowInfo) throws {
        guard wantsWindow, info == nil, window.valid else { return try end("Cannot share this window") }
        info = window
        try peer.send(.app(bundle, name, true), id: 1)
        try show()
    }

    private func show() throws {
        guard window == 0 else { return }
        if info == nil {
            if !wantsWindow {
                wantsWindow = true
                choose?()
            }
            return
        }
        window = 1
        try refresh(changedSize: true)
    }

    func update(_ next: WindowInfo) throws {
        guard let old = info, old != next else { return }
        guard next.valid else { return try end("Window outside supported size range") }
        info = next
        let resized = old.points != next.points
        if resized {
            ceiling = 4096
            onResize?()
        }
        if window != 0 { try refresh(changedSize: resized, dragging: resized && deferResize) }
    }

    func measuredCorner(_ radius: Float) throws {
        guard radius != corner, !peer.ended, window != 0 else { return }
        corner = radius
        try refresh(changedSize: false)
    }

    private func refresh(changedSize: Bool, dragging: Bool = false) throws {
        guard let info else { return }
        if changedSize {
            guard geometry < UInt32.max else { return try end("Geometry exhausted") }
            geometry += 1
        }
        guard try peer.send(.window(info.description(geometry: geometry, corner: corner)), id: window)
        else { return try end("Invalid window geometry") }
        if dragging, layout != nil {
            // Keep the encoder and its outstanding credit. Retire the old
            // capture so neither a late completion nor REDRAW can relabel it.
            generation += 1
            invalidateFrame?()
            resizeDeadline = ProcessInfo.processInfo.systemUptime + 0.2
        } else if changedSize { restart() }
    }

    func settleResize(now: TimeInterval) {
        guard let resizeDeadline, now >= resizeDeadline, !peer.ended else { return }
        restart()
    }

    func useVideoRange() throws {
        guard useBGRA, !peer.ended else { return }
        useBGRA = false
        corner = 0
        try refresh(changedSize: true)
    }

    private func restart() {
        guard let info else { return }
        generation += 1
        resizeDeadline = nil
        layout = credit.live ? PictureLayout(info.points, scale: scale, ceiling: ceiling, pad: useBGRA) : nil
        configure?(pixels)
    }

    func failedEncoding() throws {
        guard let smaller = pixels?.smallerCeiling else {
            return try end("H.264 encoding failed at the smallest size")
        }
        ceiling = smaller
        try peer.send(.notice(2, "Retrying H.264 at fewer pixels"), id: window)
        try refresh(changedSize: true)
    }

    func publish(_ unit: AccessUnit, captured: UInt64, generation token: UInt64) throws {
        guard token == generation, ready, let info, let layout else { return }
        let pixels = layout.coded
        let covered = resizeDeadline == nil ? layout.points : layout.stretched(to: info.points)
        let number = try credit.issue(key: unit.key)
        let picture = Picture(number: number, geometry: geometry, serial: serial,
                              width: UInt16(pixels.width), height: UInt16(pixels.height),
                              pointsWide: Float(covered.width), pointsHigh: Float(covered.height),
                              captured: captured, key: unit.key, annexB: unit.annexB)
        try peer.send(.picture(picture), id: window)
        onPicture?()
    }

    func end(_ reason: String = "", code: UInt8? = nil) throws {
        guard !peer.ended else { return }
        generation += 1
        resizeDeadline = nil
        layout = nil
        configure?(nil)
        if window != 0 { try peer.send(.windowGone, id: window) }
        try peer.send(.bye(code ?? (reason.isEmpty ? 0 : 3), reason))
    }

    func restrictSharing(_ state: ScreenState) throws {
        guard state != .available, !peer.ended else { return }
        if state == .unknown {
            return try end("Cannot determine the Mac screen lock state. Start sharing from the Mac login session.")
        }
        // Lock changes session state, not the capture permission.
        try peer.send(.status(true, .viewOnly, 1, false))
        try end("Screen locked. Reconnect to choose a window again.")
    }

    func receive(id: UInt32, message: Viewer) throws {
        switch message {
        case .hello(_, _, _, _, let requested, let codecs):
            guard codecs.contains(1) else { return try end("H.264 required") }
            scale = CGFloat(requested)
            try peer.send(.status(true, .viewOnly, 0, false))
        case .ping(let token):
            lastPing = ProcessInfo.processInfo.systemUptime
            try peer.send(.pong(token))
        case .show(let on) where id == 0 || id == 1:
            guard on else { return try end() }
            try show()
        case .open where id == 1:
            try show()
        case .button(_, let seq, _, _, _), .scroll(_, let seq, _, _, _, _, _),
             .key(_, let seq, _, _, _, _, _, _):
            try peer.send(.result(seq, 3), id: id)
        default:
            guard id == window, window != 0 else { return }
            switch message {
            case .close: try end()
            case .shown(let number, _):
                credit.shown(number)
                if ready { pictureDue?(false) }
            case .live(let on):
                credit.reset(live: on)
                restart()
            case .redraw:
                credit.reset(live: credit.live)
                generation += 1
                if ready { pictureDue?(true) }
            case .size(let next, _, _, let requested) where next > serial:
                serial = next
                let changed = scale != CGFloat(requested)
                scale = CGFloat(requested)
                if changed {
                    ceiling = 4096
                    try refresh(changedSize: true)
                }
                else {
                    generation += 1
                    if credit.live { pictureDue?(true) }
                }
            default: break
            }
        }
    }
}
