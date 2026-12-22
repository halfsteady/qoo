import Foundation

// No AppKit or Accessibility access. Model the two participants over a pipe.
private func check(_ condition: Bool, line: Int = #line) throws {
    guard condition else { throw ProbeFailure.stopped("Input test failed at \(line)") }
}
private func rejected(_ action: () throws -> Void) throws {
    do { try action() } catch ProbeFailure.stopped { return }
    throw ProbeFailure.stopped("Accepted an out-of-order trial")
}

@main struct InputTests {
    static func main() async throws {
        try check(Trial.groups.flatMap { $0 } == Trial.allCases)
        try check(Trial.groups.filter { $0.count > 1 } == [[.focusSecond, .keySecond], [.focusOther, .keyOther]])
        try check(Trial.allCases.filter(\.windowEvent) == [.clickWindow, .firstMouseWindow])
        try check(Trial.allCases.filter(\.withID) == [.clickID, .firstMouseID, .scrollID])
        for steps in Trial.groups + Trial.groups {
            var flow = SequenceGuard(steps)
            let initial = flow.tag
            try rejected { _ = try flow.dispatch(initial) }
            try flow.begin()
            try rejected { try flow.begin() }
            for expected in steps {
                let tag = flow.tag
                try rejected { _ = try flow.dispatch(tag - 1) }
                try rejected { try flow.measure(tag) }
                try check(!flow.inFlight)
                try rejected { _ = try flow.dispatch(tag) }
                try rejected { _ = try flow.prepare(tag - 1) }
                try check(try flow.prepare(tag) == expected)
                try check(!flow.inFlight)
                try rejected { _ = try flow.prepare(tag) }
                try rejected { try flow.measure(tag) }
                try rejected { _ = try flow.dispatch(tag - 1) }
                try check(try flow.dispatch(tag) == expected)
                try check(flow.inFlight)
                try rejected { _ = try flow.dispatch(tag) }
                try rejected { _ = try flow.complete(tag) }
                try flow.measure(tag)
                try rejected { _ = try flow.complete(tag + 1) }
                try check(flow.inFlight)
                try check(try flow.complete(tag) == expected)
                try check(!flow.inFlight)
                try rejected { _ = try flow.complete(tag) }
            }
            try check(flow.step == nil)
            let last = flow.tag
            try rejected { _ = try flow.dispatch(last) }
        }
        print("PASS two trial sequences, stale tags, repeated dispatch and premature results")

        let quiet = FixtureFocus(active: false, key: nil, changes: 0, yielded: false, parentMatches: true)
        let foreground = FixtureFocus(active: true, key: "main", changes: 2, yielded: true, parentMatches: true)
        let returned = FixtureFocus(active: false, key: nil, changes: 2, yielded: true, parentMatches: true)
        var startup = Startup()
        func sample(_ t: Double, _ b: FixtureFocus, front: Startup.Front = .a,
                    editing: Bool = true) throws -> Startup.Decision {
            try startup.sample(front: front, active: front == .a, key: front == .a && editing,
                               editing: editing, b: b, at: t)
        }
        // A resigns before B announces its windows, as can happen on launch.
        startup.lostFocus()
        try check(try sample(0, foreground, front: .unknown) == .wait)
        try check(try sample(0.1, foreground, front: .b) == .activateA)
        try check(try sample(0.2, foreground, front: .b) == .wait)
        try check(try sample(0.3, returned, editing: false) == .restoreEditor)
        try check(try sample(0.4, returned) == .wait)
        try check(try sample(0.5, returned) == .wait)
        try check(try sample(0.61, returned) == .ready)
        try check(startup.losses == 1 && startup.detail.contains("yielded=true"))
        startup = Startup()
        try check(try sample(1, quiet) == .wait)
        startup.lostFocus()
        try check(try sample(1.25, quiet) == .wait)
        try check(try sample(1.5, returned) == .wait)
        try check(try sample(1.75, returned) == .ready)
        try check(try sample(2, foreground) == .wait)
        let unrelated = Startup.Front.other("org.example.fixture")
        do {
            _ = try sample(2.1, foreground, front: unrelated)
            throw ProbeFailure.stopped("Accepted another foreground app")
        } catch ProbeFailure.stopped(let reason) {
            try check(reason == "Another app became frontmost during setup bundle=org.example.fixture")
            try check(!startup.detail.contains("org.example.fixture"))
        }
        try check(Startup.Front.other(nil).stopDetail == " bundle=unknown")
        for front in [Startup.Front.b, .unknown, unrelated] {
            try check(!front.canRecover(active: true, childRunning: false))
        }
        try check(!Startup.Front.a.canRecover(active: false, childRunning: false))
        try check(!Startup.Front.a.canRecover(active: true, childRunning: true))
        try check(Startup.Front.a.canRecover(active: true, childRunning: false))
        try check(Startup.Front.a.stopDetail.isEmpty && Startup.Front.b.stopDetail.isEmpty)
        let own = URL(fileURLWithPath: #filePath).absoluteURL
        let relative = URL(fileURLWithPath: own.lastPathComponent, relativeTo: own.deletingLastPathComponent())
        try check(FixtureFocus.sameExecutable(relative, own))
        try check(!FixtureFocus.sameExecutable(nil, nil))
        try check(!FixtureFocus.sameExecutable(own.appendingPathExtension("other"), own))
        let mismatch = FixtureFocus(active: true, key: "main", changes: 2, yielded: false, parentMatches: false)
        startup = Startup()
        try check(try sample(3, mismatch, front: .b) == .wait)
        try check(startup.detail.contains("parent mismatch"))
        print("PASS recovery waits for foreground, parent path comparison and interruption diagnostics")
        var setup = SequenceGuard([.key], setupOnly: true)
        try setup.begin()
        let setupTag = setup.tag
        try check(try setup.prepare(setupTag) == .key)
        try rejected { _ = try setup.dispatch(setupTag) }
        try check(!setup.inFlight)
        print("PASS launch focus handoff, stable interval, unrelated app rejection and setup without dispatch")

        var lookups = 0
        let delayed = try await findControl { () -> String? in
            lookups += 1
            return lookups == 3 ? "verified" : nil
        }
        try check(delayed.hit == "verified" && delayed.tries == 3 && lookups == 3)
        let missing = try await findControl { nil as String? }
        try check(missing.hit == nil && (1...10).contains(missing.tries))
        let immediate = try await findControl { "ready" }
        try check(immediate.tries == 1 && immediate.hit == "ready")
        print("PASS delayed, absent and immediate control lookup")

        var focus = FocusEvidence(sent: 10)
        try rejected { try focus.record(window: "main", activated: true, at: 9.9) }
        try check(!focus.tookFocus && focus.summary.isEmpty)
        try focus.record(window: "second", activated: false, at: 10.01)
        try check(focus.tookFocus && focus.key == "second@10ms" && focus.active == nil)
        try focus.record(window: nil, activated: true, at: 10.023)
        try focus.record(window: "main", activated: true, at: 10.6)
        try check(focus.summary.contains("key=second@10ms active=23ms"))
        print("PASS activation and first key window timing")

        var click = Observation()
        click.down = "[window=none,number=0,inside=false,hit=false]"
        for trial in Trial.allCases.filter(\.click) {
            var state = click
            try check(state.result(trial, axSucceeded: false) == "unconfirmed")
            state.mouseDown = trial.control
            try check(state.result(trial, axSucceeded: false) == "unconfirmed")
            state.action = trial.control
            try check(state.result(trial, axSucceeded: false) == "confirmed")
            state.action = .other
            try check(state.result(trial, axSucceeded: false) == "unconfirmed")
        }
        var ax = Observation()
        try check(ax.result(.press, axSucceeded: true) == "unconfirmed")
        ax.action = .normal
        try check(ax.result(.press, axSucceeded: false) == "unconfirmed")
        try check(ax.result(.press, axSucceeded: true) == "confirmed")
        try check(ax.result(.focusSecond, axSucceeded: false) == "AX unconfirmed")
        try check(ax.result(.focusOther, axSucceeded: true) == "AX readback confirmed")
        for trial in Trial.allCases.filter(\.key) {
            var key = Observation()
            key.key = true
            try check(key.result(trial, axSucceeded: false) == "unconfirmed")
            key.changed = trial.control
            try check(key.result(trial, axSucceeded: false) == "confirmed")
            key.changed = trial.control == .first ? .second : .first
            try check(key.result(trial, axSucceeded: false).hasPrefix("routed to"))
        }
        var scroll = Observation()
        scroll.scroll = true
        try check(scroll.result(.scroll, axSucceeded: false) == "unconfirmed")
        scroll.offset = 72
        try check(scroll.result(.scroll, axSucceeded: false) == "confirmed")
        try check(scroll.result(.scrollID, axSucceeded: false) == "confirmed")
        scroll.scroll = false
        try check(scroll.result(.scroll, axSucceeded: false) == "unconfirmed")
        print("PASS mouse delivery vs action, AX, misrouted keys and measured scrolling")

        let pipe = Pipe()
        var events = [String]()
        let reader = pipe.fileHandleForReading
        let writer = pipe.fileHandleForWriting
        receive(Reply.self, from: reader) { reply in
            switch reply {
            case .ready(11, 22): events.append("ready")
            case .startup(let state) where state.yielded && state.key == "main": events.append("startup")
            case .armed(42, _, _): events.append("armed")
            case .focus(42, "main", true, 10): events.append("focus")
            case .tracking(42, _): events.append("tracking")
            case let .measured(42, observation) where observation.down == click.down: events.append("measured")
            case .stopped("focus"): events.append("stopped")
            case nil: events.append("closed")
            default: events.append("wrong")
            }
        }
        let ready = try JSONEncoder().encode(Reply.ready(11, 22))
        try writer.write(contentsOf: ready.prefix(3))
        try writer.write(contentsOf: ready.dropFirst(3) + Data([10]))
        try send(Reply.startup(foreground), to: writer)
        try send(Reply.armed(42, .zero, .zero), to: writer)
        try send(Reply.focus(42, "main", true, 10), to: writer)
        try send(Reply.tracking(42, click), to: writer)
        try send(Reply.measured(42, click), to: writer)
        try send(Reply.stopped("focus"), to: writer)
        try writer.write(contentsOf: Data("broken\n".utf8))
        try writer.close()
        for _ in 0..<100 where events.last != "closed" { try await Task.sleep(for: .milliseconds(10)) }
        try check(events == ["ready", "startup", "armed", "focus", "tracking", "measured", "stopped", "closed"])
        print("PASS ordered reports, interruption and malformed pipe shutdown")
    }
}
