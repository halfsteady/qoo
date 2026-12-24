import Foundation

struct WindowDescription {
    let app, instance, geometry, parent: UInt32
    let role, capabilities: UInt8
    let x, y, width, height: Float
    let minWidth, minHeight, maxWidth, maxHeight, corner: Float
    let title: String

    // Use the viewer's display limit. Stop before a partial character.
    var displayTitle: String {
        var end = title.startIndex
        var remaining = 1024
        while end < title.endIndex {
            let next = title.index(after: end)
            remaining -= title[end..<next].utf8.count
            if remaining < 0 { break }
            end = next
        }
        return String(title[..<end])
    }
}

struct Picture {
    let number, geometry, serial: UInt32
    let width, height: UInt16
    let pointsWide, pointsHigh: Float
    let captured: UInt64
    let key: Bool
    let annexB: Data
}

enum PointerShape {
    case standard(UInt8)
    case custom(UInt16, UInt16, UInt16, UInt16, Float, Data)
}

enum InputStatus: UInt8 {
    case forbidden, allowed, viewOnly
}

enum Host {
    case hello(String), bye(UInt8, String), status(Bool, InputStatus, UInt8, Bool)
    case app(String, String, Bool), icon(Data), appGone, window(WindowDescription), windowGone
    case picture(Picture), ask(UInt8, UInt32), pointer(PointerShape)
    case caret(Float, Float, Float, UInt32)
    case notice(UInt8, String), result(UInt32, UInt8), pong(UInt64)

    func packet(id: UInt32 = 0) throws -> Packet {
        var b = Body()
        let kind: UInt16
        switch self {
        case let .hello(name):
            kind = 1
            b.put(UInt32(0x514d4143))
            b.put(UInt16(1))
            b.put(UInt16(0))
            try b.string(name)
        case let .bye(reason, text):
            kind = 2
            b.byte(reason)
            try b.string(text)
        case let .status(capture, input, session, front):
            guard session <= 2 else { throw HostError.invalidMessage }
            kind = 3
            b.flag(capture)
            b.byte(input.rawValue)
            b.byte(session)
            b.flag(front)
        case let .app(bundle, name, running):
            kind = 0x10
            try b.string(bundle)
            try b.string(name)
            b.flag(running)
        case let .icon(data):
            kind = 0x11
            b.append(data)
        case .appGone: kind = 0x12
        case let .window(w):
            kind = 0x20
            let limits = [w.minWidth, w.minHeight, w.maxWidth, w.maxHeight]
            guard id > 0, w.app > 0, w.instance > 0, w.geometry > 0, w.parent != id,
                  w.role <= 5 else { throw HostError.invalidMessage }
            guard abs(w.x) <= 65536, abs(w.y) <= 65536,
                  (1...32768).contains(w.width), (1...32768).contains(w.height),
                  limits.allSatisfy({ (0...32768).contains($0) }),
                  w.corner >= 0, w.corner <= min(w.width, w.height) / 2 else { throw HostError.invalidGeometry }
            for n in [w.app, w.instance, w.geometry, w.parent] { b.put(n) }
            b.byte(w.role)
            b.byte(w.capabilities)
            for n in [w.x, w.y, w.width, w.height] + limits + [w.corner] { try b.float(n) }
            try b.string(w.displayTitle)
        case .windowGone: kind = 0x21
        case let .picture(p):
            kind = 0x22
            guard p.number > 0, p.geometry > 0, (2...16384).contains(p.width),
                  (2...16384).contains(p.height), Int(p.width) * Int(p.height) <= 36_000_000,
                  (1...32768).contains(p.pointsWide), (1...32768).contains(p.pointsHigh),
                  !p.annexB.isEmpty else { throw HostError.invalidMessage }
            b.put(p.number)
            b.put(p.geometry)
            b.put(p.serial)
            b.byte(1)
            b.flag(p.key)
            b.put(p.width)
            b.put(p.height)
            try b.float(p.pointsWide)
            try b.float(p.pointsHigh)
            b.put(p.captured)
            b.append(p.annexB)
        case let .ask(what, sequence):
            kind = 0x23
            b.byte(what)
            b.put(sequence)
        case let .pointer(shape):
            kind = 0x24
            switch shape {
            case .standard(let code):
                guard code < 255 else { throw HostError.invalidMessage }
                b.byte(code)
            case let .custom(w, h, x, y, scale, data):
                guard (1...512).contains(w), (1...512).contains(h), x < w, y < h,
                      (0.5...8).contains(scale), data.count == Int(w) * Int(h) * 4
                else { throw HostError.invalidMessage }
                b.byte(255)
                for n in [w, h, x, y] { b.put(n) }
                try b.float(scale)
                b.append(data)
            }
        case let .notice(what, text):
            kind = 0x25
            b.byte(what)
            try b.string(text)
        case let .result(sequence, result):
            guard sequence != 0, result <= 4 else { throw HostError.invalidMessage }
            kind = 0x26
            b.put(sequence)
            b.byte(result)
        case let .caret(x, y, height, geometry):
            guard geometry != 0, x >= 0, y >= 0, height >= 0 else { throw HostError.invalidMessage }
            kind = 0x8020
            try b.float(x)
            try b.float(y)
            try b.float(height)
            b.put(geometry)
        case let .pong(value):
            kind = 0x50
            b.put(value)
        }
        guard id != 0 || [1, 2, 3, 0x25, 0x50].contains(kind) else { throw HostError.invalidMessage }
        return Packet(kind: kind, id: id, body: b.data)
    }
}
