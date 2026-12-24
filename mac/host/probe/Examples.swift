import Foundation

// Independent expectations for the examples shared with the Linux viewer.
// Tests exercise the direction implemented on each side of the Mac codec.
func checkExamples(path: String) throws {
    let actor = ActorID(cursor: 2, who: 1)
    let point = Location(x: 12.5, y: 40, geometry: 3, held: 8)
    let viewer: [(UInt32, Viewer)] = [
        (0, .hello(0, "example 1.0", 1600, 900, 2, [1])),
        (0, .hello(0, "example 1.0", 0, 0, 1, [1])), (0, .bye(0, "")),
        (0, .show(true)), (1, .open), (1, .icon), (11, .size(1, 794, 834, 1.5)),
        (11, .close), (11, .shown(2, 3900)), (12, .dismiss), (11, .redraw), (11, .live(false)),
        (11, .focus(actor, true)), (11, .motion(actor, point)), (11, .button(actor, 41, point, 0, true)),
        (11, .scroll(actor, 42, point, 0, -7.5, true, false)),
        (11, .key(actor, 43, 8, 99, true, false, 8, "")),
        (11, .key(actor, 44, 65535, 233, true, true, 0, "é")),
        (11, .leave(actor)), (0, .ping(1099511627781))
    ]
    func window(_ popup: Bool) -> Host {
        .window(WindowDescription(app: 1, instance: 7, geometry: 3, parent: popup ? 11 : 0,
                                  role: popup ? 2 : 0, capabilities: popup ? 0 : 7,
                                  x: popup ? 250 : 0, y: popup ? -20.25 : 0,
                                  width: 500.5, height: 320, minWidth: 200, minHeight: 100,
                                  maxWidth: 0, maxHeight: 0, corner: popup ? 160 : 10,
                                  title: popup ? "" : "Größe – 1"))
    }
    let host: [(UInt32, Host)] = [
        (0, .hello("example 1.0")), (0, .bye(1, "too old")), (0, .status(true, .forbidden, 1, true)),
        (1, .app("com.example.Notes", "Notes", true)), (1, .icon(hex("89504e47"))), (2, .appGone),
        (11, window(false)), (12, window(true)), (11, .windowGone),
        (11, .picture(Picture(number: 2, geometry: 3, serial: 1, width: 1000, height: 640,
                              pointsWide: 500, pointsHigh: 320, captured: 1234567890123,
                              key: true, annexB: hex("000000016588")))),
        (11, .ask(1, 41)), (7, .pointer(.standard(9))),
        (7, .pointer(.custom(2, 1, 1, 0, 2, hex("0102030405060708")))),
        (11, .notice(1, "A dialog is open on the Mac")), (11, .result(41, 2)),
        (0, .pong(1099511627781)),
        (11, .caret(60.5, 40, 17, 3)), (11, .caret(0, 0, 0, 3))
    ]
    let file = try String(contentsOfFile: path, encoding: .utf8)
    var sent = 0, read = 0, rejected = 0
    for row in file.split(separator: "\n") where !row.hasPrefix("#") {
        let fields = row.split(separator: " ", maxSplits: 3)
        guard fields.count >= 3, fields[2].count.isMultiple(of: 2),
              fields[2].allSatisfy({ $0.isASCII && $0.isHexDigit }) else {
            throw ProbeError("Invalid fixture row")
        }
        let bytes = hex(String(fields[2]))
        switch fields[0] {
        case "viewer":
            let input = try packets(bytes)
            guard read < viewer.count, input.count == 1, input[0].id == viewer[read].0,
                  try Viewer.decode(input[0]) == viewer[read].1 else {
                throw ProbeError("Viewer example mismatch at \(fields[1])")
            }
            read += 1
        case "host":
            guard sent < host.count, try host[sent].1.packet(id: host[sent].0).framed() == bytes
            else { throw ProbeError("Host example mismatch at \(fields[1])") }
            sent += 1
        case "bad-viewer":
            try refused(bytes)
            rejected += 1
        case "bad-host": continue // These exercise the C reader.
        default: throw ProbeError("Unknown example direction")
        }
    }
    guard sent == host.count, read == viewer.count, rejected >= 12 else {
        throw ProbeError("Missing wire examples")
    }
    print("PASS shared examples — \(sent) written, \(read) read, \(rejected) rejected")
}
