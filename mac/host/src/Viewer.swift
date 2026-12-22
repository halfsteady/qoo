import Foundation

struct ActorID: Equatable {
    let cursor: UInt32
    let who: UInt8
}

struct Location: Equatable {
    let x, y: Float
    let geometry: UInt32
    let held: UInt8
}

// The packet header supplies the target ID. The host consumes these events.
// Unknown trailing fields are allowed for minor-version extensions.
enum Viewer: Equatable {
    case hello(UInt16, String, Float, Float, Float, [UInt8])
    case bye(UInt8, String)
    case show(Bool), open, icon, close, dismiss, redraw, live(Bool)
    case size(UInt32, Float, Float, Float), shown(UInt32, UInt32), ping(UInt64)
    case focus(ActorID, Bool), leave(ActorID), motion(ActorID, Location)
    case button(ActorID, UInt32, Location, UInt8, Bool)
    case scroll(ActorID, UInt32, Location, Float, Float, Bool, Bool)
    case key(ActorID, UInt32, UInt16, UInt32, Bool, Bool, UInt8, String)

    static func decode(_ packet: Packet) throws -> Viewer? {
        let kind = packet.kind
        if kind & 0x8000 != 0 { return nil }
        guard packet.id != 0 || [0x101, 0x102, 0x110, 0x150].contains(kind)
        else { throw WireError.malformed }
        var f = Fields(packet.body)
        let dimensions: ClosedRange<Float> = 1...32768
        switch kind {
        case 0x101:
            guard try f.u32() == 0x514d4143 else { throw WireError.malformed }
            guard try f.u16() == 1 else { throw WireError.wrongVersion }
            let minor = try f.u16(), name = try f.string()
            // The viewer greets us before it has a Wayland output.
            let w = try f.float(), h = try f.float(), scale = try f.float(0.5...4)
            guard (w == 0 && h == 0) || (dimensions.contains(w) && dimensions.contains(h))
            else { throw WireError.malformed }
            let count = try f.u8()
            var codecs = [UInt8]()
            for _ in 0..<count { codecs.append(try f.u8()) }
            return .hello(minor, name, w, h, scale, codecs)
        case 0x102: return try .bye(f.u8(), f.string())
        case 0x110: return try .show(f.flag())
        case 0x111: return .open
        case 0x112: return .icon
        case 0x120: return try .size(f.nonzero(), f.float(dimensions), f.float(dimensions), f.float(0.5...4))
        case 0x121: return .close
        case 0x122: return try .shown(f.u32(), f.u32())
        case 0x123: return .dismiss
        case 0x124: return .redraw
        case 0x125: return try .live(f.flag())
        case 0x150: return try .ping(f.read())
        case 0x130...0x135: break
        default: throw WireError.malformed
        }
        let actor = try ActorID(cursor: f.u32(), who: f.u8())
        guard actor.who <= 2 else { throw WireError.malformed }
        switch kind {
        case 0x130: return try .focus(actor, f.flag())
        case 0x135: return .leave(actor)
        case 0x134:
            let sequence = try f.nonzero(), key = try f.u16(), letter = try f.u32()
            let down = try f.flag(), repeated = try f.flag(), held = try f.u8(), text = try f.string()
            guard Unicode.Scalar(letter) != nil, text.isEmpty || held & 14 == 0
            else { throw WireError.malformed }
            return .key(actor, sequence, key, letter, down, repeated, held, text)
        default:
            let sequence: UInt32 = kind == 0x131 ? 0 : try f.nonzero()
            let point = try Location(x: f.float(-65536...65536), y: f.float(-65536...65536),
                                     geometry: f.nonzero(), held: f.u8())
            if kind == 0x131 { return .motion(actor, point) }
            if kind == 0x132 {
                let button = try f.u8()
                guard button <= 2 else { throw WireError.malformed }
                return try .button(actor, sequence, point, button, f.flag())
            }
            return try .scroll(actor, sequence, point, f.float(), f.float(), f.flag(), f.flag())
        }
    }
}
