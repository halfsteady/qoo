private let actor = ActorID(cursor: 0, who: 0) // Current Linux viewer
private let other = ActorID(cursor: 7, who: 1)
private let point = Location(x: 23, y: 45, geometry: 1, held: 0)
private let windows: [UInt32: UInt32] = [8: 1, 9: 1]

private func fresh() -> InputOrder {
    var input = InputOrder()
    input.begin(actor, windows: windows)
    input.receive(8, .focus(actor, true))
    return input
}

private func key(_ n: UInt32, down: Bool = true, repeat again: Bool = false,
                 text: String = "", code: UInt16 = 8, letter: UInt32 = 99) -> Viewer {
    .key(actor, n, code, letter, down, again, 0, text)
}

private func button(_ n: UInt32, _ down: Bool) -> Viewer {
    .button(actor, n, point, 0, down)
}

private func scroll(_ n: UInt32) -> Viewer {
    .scroll(actor, n, point, 0, 1, true, false)
}

private func check(_ value: Bool, line: Int = #line) {
    precondition(value, "order test failed at line \(line)")
}

// Check every outgoing packet, including its target and sequence number.
// A barrier may answer a later message before another window drains.
private func verify(_ input: InputOrder, _ expected: [(UInt32, UInt8)], line: Int = #line) throws {
    try verifyResults(input.results, expected, line: line)
}

private func verifyResults(_ results: [(UInt32, Host)], _ expected: [(UInt32, UInt8)], line: Int = #line) throws {
    var unseen = Set(1...UInt32(expected.count))
    for (id, message) in results {
        let packet = try message.packet(id: id)
        var fields = Fields(packet.body)
        let n = try fields.u32(), outcome = try fields.u8()
        check(packet.kind == 0x26 && packet.body.count == 5 && unseen.remove(n) != nil, line: line)
        check(expected[Int(n - 1)] == (packet.id, outcome), line: line)
    }
    check(unseen.isEmpty, line: line)
}

private func geometry() throws {
    var input = fresh()
    input.receive(8, .motion(actor, point))
    input.receive(8, button(1, true))
    input.drain()
    input.receive(8, scroll(2))
    input.receive(8, button(3, false))
    input.receive(8, button(4, true))
    input.receive(8, .motion(actor, point))
    input.resize(8, to: 2)
    input.drain()
    check(input.poster.posts.map(\.event) == [.motion(point), .button(0, true), .button(0, false)])
    try verify(input, [(8,0), (8,2), (8,0), (8,2)])
}

private func focusAndLeave() throws {
    var input = fresh()
    input.receive(8, button(1, true))
    input.receive(8, key(2))
    input.drain()
    input.receive(8, key(3, text: "last", code: 1))
    input.receive(8, .focus(actor, false))
    check(input.poster.posts.count == 2)
    input.receive(9, .focus(actor, true))
    input.receive(9, key(4))
    input.receive(8, scroll(5))
    input.receive(8, .leave(actor))
    input.drain()
    input.receive(8, key(6))
    input.receive(9, .focus(other, false))
    input.receive(9, key(7, down: false))
    input.drain()
    check(input.poster.posts.map(\.id) == [8, 8, 8, 8, 9, 8, 8, 9])
    check(input.poster.posts.map(\.event) == [.button(0, true), .key(8, true, false), .text("last"),
          .key(8, false, false), .key(8, true, false), .scroll(point, 0, 1, true, false),
          .button(0, false), .key(8, false, false)])
    try verify(input, [(8,0), (8,0), (8,0), (9,0), (8,0), (8,1), (9,0)])
}

private func focusOutsideTurn() throws {
    var input = fresh()
    input.receive(8, key(1))
    input.drain()
    input.receive(8, key(2, repeat: true))
    input.receive(10, .focus(actor, true))
    input.receive(8, key(3, text: "stale"))
    input.receive(10, key(4, text: "unapproved"))
    input.receive(8, .focus(actor, true))
    input.drain()
    check(input.poster.posts.map(\.event) == [.key(8, true, false), .key(8, true, true), .key(8, false, false)])
    try verify(input, [(8,0), (8,0), (8,1), (10,3)])
}

private func edgeClicksAndTyping() throws {
    var input = fresh()
    input.receive(8, button(1, true))
    input.receive(8, button(2, false))
    input.receive(8, .leave(actor))
    input.receive(8, key(3))
    input.receive(8, key(4, down: false))
    input.receive(8, .focus(actor, false))
    input.receive(8, key(5, text: "no focus"))
    input.receive(9, .focus(actor, true))
    input.receive(9, key(6, text: "next"))
    input.drain()
    check(input.poster.posts.map(\.event) == [.button(0, true), .button(0, false),
          .key(8, true, false), .key(8, false, false), .text("next")])
    check(input.poster.posts.map(\.id) == [8, 8, 8, 8, 9])
    try verify(input, [(8,0), (8,0), (8,0), (8,0), (8,1), (9,0)])
}

private func motionBurst() throws {
    var input = fresh()
    for x in 0...500 {
        input.receive(8, .motion(actor, Location(x: Float(x), y: 0, geometry: 1, held: 0)))
    }
    input.receive(9, .motion(actor, point))
    input.receive(8, .motion(actor, point))
    input.receive(8, button(1, true))
    input.receive(8, .motion(actor, point))
    input.receive(8, .leave(actor))
    input.receive(8, .motion(actor, point))
    input.drain()
    check(input.poster.posts.map(\.id) == [8, 9, 8, 8, 8, 8, 8])
    check(input.poster.posts.map(\.event) == [.motion(Location(x: 500, y: 0, geometry: 1, held: 0)),
          .motion(point), .motion(point), .button(0, true), .motion(point), .button(0, false), .motion(point)])
    try verify(input, [(8,0)])
}

private func typing() throws {
    var input = fresh()
    input.poster.layout[99] = 42
    input.receive(8, key(1))
    input.drain()
    input.poster.layout[99] = 9
    input.receive(8, key(2, repeat: true, letter: 100))
    input.receive(8, key(3, down: false))
    input.receive(8, key(4, text: "Z"))
    input.receive(8, key(5, repeat: true, text: "z"))
    input.receive(8, key(6, down: false))
    input.receive(8, key(7, text: "é", code: .max, letter: 0))
    input.receive(8, key(8, repeat: true, text: "é", code: .max, letter: 0))
    input.drain()
    input.stop()
    check(input.poster.posts.map(\.event) == [.key(42, true, false), .key(42, true, true),
          .key(42, false, false), .text("Z"), .text("z"), .text("é"), .text("é")])
    try verify(input, Array(repeating: (8,0), count: 8))
}

private func refusals() throws {
    var input = fresh()
    input.poster.refuseNextPress = true
    input.receive(8, key(1))
    input.receive(8, key(2, down: false))
    input.receive(8, key(3, repeat: true))
    input.receive(8, .button(other, 4, point, 0, true))
    input.receive(10, button(5, true))
    input.receive(8, button(6, true))
    input.receive(9, button(7, false))
    input.drain()
    input.stop()
    check(input.poster.posts.map(\.id) == [8, 8])
    check(input.poster.posts.map(\.event) == [.button(0, true), .button(0, false)])
    try verify(input, [(8,3), (8,3), (8,3), (8,1), (10,3), (8,0), (9,3)])
}

private func barriers() throws {
    for barrier in ["lock", "sleep", "disconnect", "untick", "handoff"] {
        var input = fresh()
        input.receive(8, key(1))
        input.receive(8, button(2, true))
        input.drain()
        input.receive(8, key(3, repeat: true))
        input.receive(8, button(4, false))
        input.receive(8, .focus(actor, false))
        input.receive(8, .leave(actor))
        input.receive(9, scroll(5))
        switch barrier {
        case "untick": input.untick(8)
        case "handoff": input.begin(other, windows: windows)
        default: input.stop(disconnect: barrier == "disconnect")
        }
        input.drain()
        input.stop()
        input.begin(actor, windows: windows)
        input.receive(8, .focus(actor, true))
        input.receive(8, key(6, down: false))
        input.drain()
        check(input.poster.posts.prefix(4).map(\.event) == [.key(8, true, false), .button(0, true),
              .button(0, false), .key(8, false, false)])
        check(input.poster.posts.count == (barrier == "untick" ? 5 : 4))
        if barrier == "untick" { check(input.poster.posts.last?.id == 9) }
        try verify(input, [(8,0), (8,0), (8,4), (8,4), (9,barrier == "untick" ? 0 : 4),
                           (8,barrier == "disconnect" ? 1 : 3)])
    }
}

private func overflow() throws {
    var input = fresh()
    input.receive(8, button(1, true))
    input.drain()
    for n in 2...UInt32(InputOrder.limit + 1) { input.receive(8, scroll(n)) }
    input.receive(8, button(UInt32(InputOrder.limit + 2), false))
    input.drain()
    check(input.poster.posts.map(\.event) == [.button(0, true), .button(0, false)])
    try verify(input, [(8,0)] + Array(repeating: (8,4), count: InputOrder.limit + 1))
}

private func decisions() throws {
    var model = FixtureDecisions()
    var field = FixtureDecisions.Evidence(window: 8, element: 3, kind: .text,
        focusedWindow: 8, focusedElementWindow: 8, focusedElement: 3, position: 4)
    model.turn(actor)
    model.decide(8, .focus(actor, true), field)
    model.decide(8, key(1, text: "é😀"), field)
    model.decide(8, key(2, down: false), field)
    model.decide(8, key(3), field)
    field.focusedElementWindow = 9
    model.decide(8, key(4, text: "wrong window"), field)
    field.focusedElementWindow = 8
    field.focusedWindow = 9
    model.decide(8, key(5, text: "wrong focus"), field)
    field.focusedWindow = 8
    field.focusedElement = 4
    model.decide(8, key(6, text: "wrong control"), field)
    field.focusedElement = 3
    field.writable = false
    model.decide(8, key(7, text: "read only"), field)
    field.writable = true
    field.confirmed = false
    model.decide(8, key(8, text: "once"), field)
    check(model.requests == [.insert("é😀"), .insert("once")])
    try verifyResults(model.results, [(8,0), (8,0), (8,3), (8,1), (8,1), (8,1), (8,3), (8,3)])

    model = FixtureDecisions()
    model.turn(actor)
    field.confirmed = true
    let control = FixtureDecisions.Evidence(window: 8, element: 1, kind: .button)
    model.decide(8, button(1, true), control)
    check(model.requests.isEmpty && model.results.isEmpty)
    model.decide(8, button(2, false), control)
    model.decide(8, button(3, true), field)
    model.decide(8, button(4, false), field)
    let far = Location(x: 7, y: 45, geometry: 1, held: 0)
    model.decide(8, button(5, true), field)
    field.position = 1
    model.decide(8, .button(actor, 6, far, 0, false), field)
    model.decide(8, button(7, true), control)
    model.decide(8, .motion(actor, far), control)
    model.decide(8, button(8, false), control)
    model.decide(8, button(9, true), control)
    model.decide(8, button(10, false), field)
    check(model.requests == [.press, .caret(4), .select(1, 4)])
    try verifyResults(model.results, [(8,0), (8,0), (8,0), (8,0), (8,0), (8,0), (8,3), (8,3), (8,4), (8,4)])

    model = FixtureDecisions()
    model.turn(actor)
    model.decide(8, .focus(actor, true), field)
    model.decide(8, button(1, true), control)
    model.decide(8, key(2, text: "premature"), field)
    model.decide(9, button(3, false), control)
    model.decide(8, button(4, false), control)
    check(model.requests.isEmpty)
    try verifyResults(model.results, [(8,4), (8,4), (9,4), (8,3)])

    for barrier in ["leave", "turn", "stop", "target", "resize"] {
        model = FixtureDecisions()
        model.turn(actor)
        model.decide(8, button(1, true), control)
        var changed = control
        switch barrier {
        case "leave": model.decide(8, .leave(actor), control)
        case "turn": model.turn(other)
        case "stop": model.turn(nil)
        case "target": changed.verified = false
        default: changed.geometry = 2
        }
        model.decide(8, button(2, false), changed)
        check(model.requests.isEmpty)
        let up: UInt8 = barrier == "leave" ? 3 : (barrier == "turn" || barrier == "stop" ? 1 : 4)
        try verifyResults(model.results, [(8,4), (8,up)])
    }

    model = FixtureDecisions()
    model.turn(actor)
    var bar = FixtureDecisions.Evidence(window: 8, element: 5, kind: .scrollbar)
    model.decide(8, scroll(1), bar)
    bar.scrollMeasured = true
    model.decide(8, scroll(2), bar)
    bar.offsetMoved = true
    model.decide(8, scroll(3), bar)
    bar.geometry = 2
    model.decide(8, scroll(4), bar)
    check(model.requests == [.scroll(1), .scroll(1)])
    try verifyResults(model.results, [(8,3), (8,3), (8,0), (8,2)])
    print("PASS simulated element edits, click and drag decisions, scroll evidence, cancellation and one RESULT each")
}

private func titleBars() throws {
    typealias Bar = FixtureDecisions.TitleBar
    let bar = Bar(owner: 8, width: 480, height: 24, hit: .window)
    let title = FixtureDecisions.Evidence(window: 8, element: 11, kind: .title, title: bar)
    let here = Location(x: 118, y: 12, geometry: 1, held: 0)
    func press(_ location: Location = here, who: ActorID = actor, button: UInt8 = 0) -> Viewer {
        .button(who, 1, location, button, true)
    }
    func verifyAsk(_ ask: (UInt32, Host), id: UInt32, sequence: UInt32) throws {
        let packet = try ask.1.packet(id: ask.0)
        var body = Fields(packet.body)
        let what = try body.u8(), n = try body.u32()
        check(packet.id == id && packet.kind == 0x23 && packet.body.count == 5 && what == 1 && n == sequence)
    }

    var unoffered = FixtureDecisions()
    unoffered.offered(9)
    unoffered.turn(actor)
    unoffered.decide(8, press(), title)
    check(unoffered.asks.count == 1 && unoffered.requests.isEmpty)
    try verifyResults(unoffered.results, [(8,3)])

    for hit in [Bar.Hit.window, .toolbarBackground] {
        var model = FixtureDecisions()
        model.offered(9)
        model.offered(8)
        model.turn(actor)
        var target = title
        target.title?.hit = hit
        model.decide(8, press(), target)
        check(model.asks.count == 2 && model.requests.isEmpty)
        try verifyAsk(model.asks[0], id: 9, sequence: 0)
        try verifyAsk(model.asks[1], id: 8, sequence: 1)
        try verifyResults(model.results, [(8,0)])
        // The viewer releases after starting its local move. Even over a
        // button this must not become a press, click or text selection.
        let control = FixtureDecisions.Evidence(window: 8, element: 2, kind: .button)
        model.decide(8, .motion(actor, point), control)
        model.decide(8, button(2, false), control)
        try verifyResults(model.results, [(8,0), (8,0)])
        check(model.asks.count == 2 && model.requests.isEmpty)
    }

    func refused(_ target: FixtureDecisions.Evidence, _ event: Viewer, result: UInt8 = 3) throws {
        var model = FixtureDecisions()
        model.offered(8)
        model.turn(actor)
        model.decide(8, event, target)
        check(model.asks.count == 1 && model.requests.isEmpty)
        try verifyResults(model.results, [(8,result)])
    }
    for hit in [Bar.Hit.button, .documentIcon, .content, .unknown] {
        var target = title
        target.title?.hit = hit
        try refused(target, press())
    }
    var target = title
    target.title = nil
    try refused(target, press())
    target.title = Bar(owner: 9, width: 480, height: 24, hit: .window)
    try refused(target, press())
    target = title
    target.verified = false
    try refused(target, press())
    try refused(title, press(who: other), result: 1)
    try refused(title, press(button: 1))
    try refused(title, press(Location(x: 118, y: 12, geometry: 2, held: 0)), result: 2)
    for (x, y): (Float, Float) in [(-1, 5), (480, 5), (5, -1), (5, 24), (5, .nan)] {
        try refused(title, press(Location(x: x, y: y, geometry: 1, held: 0)))
    }
    print("PASS simulated title-bar announcement, exact press ASK, release and rejected controls or stale hits")
}

@main struct Checks {
    static func main() throws {
        try geometry()
        try focusAndLeave()
        try focusOutsideTurn()
        try edgeClicksAndTyping()
        try motionBurst()
        try typing()
        try refusals()
        try barriers()
        try overflow()
        try decisions()
        try titleBars()
        print("PASS input order, simulated posts and RESULT packets")
    }
}
