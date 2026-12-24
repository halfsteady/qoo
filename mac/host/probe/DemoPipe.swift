import Foundation

// A view-only synthetic source for testing the C viewer over stdin/stdout.
// No window enumeration or event dispatch is available in this mode.
private final class DemoPipe {
    let peer: Connection
    private var credit = PictureCredit()
    private var window: UInt32 = 0
    private var shown = false
    private var serial: UInt32 = 0
    private var moved = false
    private var units = [String: AccessUnit]()

    init(_ peer: Connection) { self.peer = peer }

    private func publish() throws {
        guard shown, credit.available else { return }
        if units.isEmpty {
            try generateVideo { name, _, _, unit in self.units[name] = unit }
        }
        let name = moved ? "redraw" : "first"
        guard let key = units[name], let delta = units["delta"] else {
            throw ProbeError("Missing synthetic pictures")
        }
        try picture(key)
        if !moved && credit.available {
            try picture(delta)
            moved = true
        }
    }

    private func picture(_ unit: AccessUnit) throws {
        let number = try credit.issue(key: unit.key)
        let picture = Picture(number: number, geometry: 1, serial: serial, width: 320, height: 192,
                              pointsWide: 320, pointsHigh: 192,
                              captured: UInt64(now() * 1_000_000), key: unit.key, annexB: unit.annexB)
        try peer.send(.picture(picture), id: window)
    }

    private func show(_ on: Bool) throws {
        guard shown != on else { return }
        shown = on
        if !on {
            try peer.send(.windowGone, id: window)
            return
        }
        guard window < UInt32.max else { throw HostError.invalidMessage }
        window += 1
        credit = PictureCredit()
        moved = false
        serial = 0
        let info = WindowDescription(app: 1, instance: 1, geometry: 1, parent: 0,
                                     role: 0, capabilities: 2, x: 0, y: 0, width: 320, height: 192,
                                     minWidth: 320, minHeight: 192, maxWidth: 320, maxHeight: 192,
                                     corner: 0, title: "qoo test pattern")
        guard try peer.send(.window(info), id: window) else {
            shown = false
            return
        }
        try publish()
    }

    func receive(id: UInt32, message: Viewer) throws {
        switch message {
        case .hello(_, _, _, _, _, let codecs):
            guard codecs.contains(1) else { try peer.send(.bye(3, "H.264 required")); return }
            try peer.send(.status(true, .viewOnly, 0, false))
            try peer.send(.app("com.halfsteady.qoo.fixture", "Qoo fixture", true), id: 1)
        case .ping(let token): try peer.send(.pong(token))
        case .show(let on) where id == 0 || id == 1: try show(on)
        case .open where id == 1: try show(true)
        case .button(_, let seq, _, _, _), .scroll(_, let seq, _, _, _, _, _),
             .key(_, let seq, _, _, _, _, _, _):
            try peer.send(.result(seq, 3), id: id)
        default:
            guard shown, id == window else { return }
            switch message {
            case .close: try show(false)
            case .shown(let n, _): credit.shown(n)
            case .live(let on):
                credit.reset(live: on)
                try publish()
            case .redraw:
                credit.reset(live: credit.live)
                try publish()
            case .size(let n, _, _, _): serial = n
            default: break
            }
        }
    }
}

func runDemoPipe() throws {
    let peer = try Connection { try FileHandle.standardOutput.write(contentsOf: $0) }
    let demo = DemoPipe(peer)
    while !peer.ended {
        let bytes = FileHandle.standardInput.availableData
        if bytes.isEmpty { try peer.finish(); break }
        try peer.feed(bytes, receive: demo.receive)
    }
}
