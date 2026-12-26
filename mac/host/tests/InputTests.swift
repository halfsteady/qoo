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
    private static func foreground() throws {
        try check(FrontStep.allCases.map { $0.parts.count } == [2, 4, 2, 1, 5, 2, 2])
        try check(FrontStep.doubleClick.parts == [.left(true, 1), .left(false, 1), .left(true, 2), .left(false, 2)])
        try check(FrontStep.drag.parts == [.left(true, 1), .move(1), .move(2), .move(3), .left(false, 1)])
        var report = FrontReport()
        let other = FrontReading(window: 2)
        var target = FrontReading(window: 1, active: true, focused: true, start: CGPoint(x: 10, y: 10),
                                  end: CGPoint(x: 25, y: 15), received: true, changed: true)
        let frame = CGRect(x: 0, y: 0, width: 60, height: 50)
        try check(target.inside(frame) && !target.inside(.zero) && other.quiet)
        try check(report.summary().hasSuffix("Inconclusive"))
        for swift in [false, true] {
            for second in [false, true] {
                report.group(swift: swift, second: second)
                for step in FrontStep.allCases { try report.record(step, target: target, other: other) }
            }
        }
        try check(report.summary().hasSuffix("PASS"))
        try check(report.summary().components(separatedBy: "other quiet").count == 29)
        for bad in [FrontReading(window: 2, active: true), FrontReading(window: 2, received: true),
                    FrontReading(window: 2, changed: true), FrontReading(window: 2, unexpected: true)] {
            do {
                try report.record(.click, target: target, other: bad)
                try check(false)
            } catch FrontReport.Stop.inactiveWindow {}
        }
        target.focused = false
        do {
            try report.record(.click, target: target, other: other)
            try check(false)
        } catch FrontReport.Stop.focus {}
        target.focused = true
        for (event, effect, label) in [(true, false, "receivedOnly"), (false, true, "effectOnly"),
                                       (false, false, "unseen")] {
            target.received = event
            target.changed = effect
            var partial = FrontReport()
            try partial.record(.click, target: target, other: other)
            try check(partial.summary().contains(label) && !partial.summary().contains("PASS"))
        }
        try check(report.summary(.focus).hasSuffix("Stopped · focus"))
        print("PASS foreground example plan, 28 observations, wrong window, focus and fixed result labels")
    }

    static func main() async throws {
        try foreground()
        let groups = Trial.groups + Trial.swiftGroups
        try check(Set(Trial.groups.flatMap { $0 }) == Set(Trial.allCases))
        try check(Trial.groups.count == 37 && Trial.swiftGroups.count == 12)
        try check(groups.flatMap { $0 }.count == 63)
        for schedule in [Trial.groups, Trial.swiftGroups] {
            try check(schedule.filter { $0.count > 1 } == [[.focusSecond, .insertSecond], [.makeMain, .focusMain, .insertOther],
                                                          [.makeMain, .focusMain, .keyMain], [.raise, .focusRaised, .keyRaised]])
            try check(schedule.contains([.insertSecond]) && schedule.contains([.insertOther]))
        }
        try check(Trial.swiftGroups.flatMap { $0 }.allSatisfy { [.first, .second, .other].contains($0.control) })
        try check(Trial.allCases.filter { $0.keyCode != nil } == [.keyMain, .keyRaised, .returnKey, .backspace, .left, .selectAll])
        for steps in groups {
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
        print("PASS 49 groups, 63 steps, focus-first comparisons, stale tags and repeated dispatch")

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
        var setup = SequenceGuard([.insertFirst], setupOnly: true)
        try setup.begin()
        let setupTag = setup.tag
        try check(try setup.prepare(setupTag) == .insertFirst)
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

        let edits = Trial.allCases.filter { $0.edit != nil }
        try check(edits.count == 15)
        try check(Trial.eraseAccent.edit?.span.length == 1 && Trial.eraseCombining.edit?.span.length == 2)
        try check(Trial.eraseEmoji.edit?.index == 4 && Trial.deleteForward.edit?.index == 1)
        try check(Trial.leftEmoji.edit?.final == NSRange(location: 1, length: 0))
        try check(Trial.rightEmoji.edit?.final == NSRange(location: 5, length: 0))
        try check(Trial.shiftLeft.edit?.final == NSRange(location: 1, length: 4))
        try check(Trial.selectText.edit?.final == NSRange(location: 0, length: 6))
        for trial in edits {
            guard let edit = trial.edit else { throw ProbeFailure.stopped("Missing edit") }
            try check(trial.keyCode == nil && trial.control == .text)
            let original = edit.original as NSString
            let reported = edit.index.map { original.rangeOfComposedCharacterSequence(at: $0) }
            if let reported {
                try check(reported == edit.span && edit.selection(for: nil) == nil)
                try check(edit.selection(for: NSRange(location: 0, length: reported.length)) == nil)
                for length in 0..<reported.length {
                    try check(edit.selection(for: NSRange(location: reported.location, length: length)) == nil)
                    try check(edit.selection(for: NSRange(location: NSMaxRange(reported) - length, length: length)) == nil)
                }
            }
            guard let selection = edit.selection(for: reported) else { throw ProbeFailure.stopped("Valid range rejected") }
            var state = Observation()
            if let replacement = edit.replacement {
                let updated = original.replacingCharacters(in: selection, with: replacement)
                state.exact = updated.utf16.elementsEqual(edit.expected.utf16)
                state.selection = NSRange(location: selection.location + replacement.utf16.count, length: 0)
                state.changed = [.text]
            } else {
                state.exact = edit.original.utf16.elementsEqual(edit.expected.utf16)
                state.selection = selection
            }
            try check(state.result(trial, succeeded: true) == "confirmed")
            // Forward delete keeps the caret at its original position.
            state.selection = NSRange(location: edit.final.location == 0 ? 1 : 0, length: 0)
            try check(state.result(trial, succeeded: true) == "unconfirmed")
            state.selection = edit.final
            state.exact = false
            try check(state.result(trial, succeeded: true) == "unconfirmed")
        }
        print("PASS element-only edits, UTF-16 selection checks, partial accent and emoji ranges refused")

        for trial in Trial.allCases {
            try check(Observation().result(trial, succeeded: false) == "unconfirmed")
            guard trial.expected != nil, trial.edit == nil else { continue }
            var edit = Observation()
            edit.changed = [trial.control]
            edit.key = trial.keyCode != nil
            try check(edit.result(trial, succeeded: true) == "unconfirmed")
            edit.exact = true
            if trial == .unicodeUndo {
                try check(edit.result(trial, succeeded: true) == "inserted, undo unconfirmed")
                edit.undo = true
            }
            try check(edit.result(trial, succeeded: true) == "confirmed")
            edit.changed.append(trial.control == .first ? .other : .first)
            try check(edit.result(trial, succeeded: true).hasPrefix("routed to"))
        }
        var press = Observation()
        press.action = .normal
        try check(press.result(.press, succeeded: true) == "confirmed")
        try check(press.result(.check, succeeded: true) == "unconfirmed")
        press.menuOpened = true
        try check(press.result(.menu, succeeded: true) == "unconfirmed")
        try check(press.line(.menu, ax: "", succeeded: false, menuStatus: -25204).contains("unconfirmed"))
        press.menuClosed = true
        try check(press.result(.menu, succeeded: true) == "confirmed")
        let timedOut = press.line(.menu, ax: "", succeeded: false, menuStatus: -25204)
        try check(timedOut.contains("opened and closed, press returned -25204") && !timedOut.contains("unconfirmed"))
        var point = FixturePoint(point: .zero, end: CGPoint(x: 20, y: 10), scrollSpan: 900, scrollOrigin: 400)
        try check(point.scrollGoal(.scroll100) == 500 && point.scrollGoal(.scrollEnd) == 900)
        point.scrollOrigin = 880
        try check(point.scrollGoal(.scroll100) == 900)
        point.scrollSpan = 0
        try check(point.scrollGoal(.scroll100) == nil)
        var scroll = Observation()
        scroll.reached = true
        try check(scroll.result(.scroll100, succeeded: true) == "unconfirmed")
        scroll.offset = 100
        try check(scroll.result(.scroll100, succeeded: true) == "confirmed")
        var key = Observation()
        key.selection = NSRange(location: 2, length: 0)
        try check(key.result(.left, succeeded: true) == "unconfirmed")
        key.key = true
        try check(key.result(.left, succeeded: true) == "confirmed")
        try check(key.result(.selectAll, succeeded: true) == "unconfirmed")
        print("PASS text destination, replacement, undo, menu dismissal, key selection and measured scroll")

        let pipe = Pipe()
        var events = [String]()
        let reader = pipe.fileHandleForReading
        let writer = pipe.fileHandleForWriting
        receive(Reply.self, from: reader) { reply in
            switch reply {
            case .ready(11, 22): events.append("ready")
            case .startup(let state) where state.yielded && state.key == "main": events.append("startup")
            case let .armed(42, sample) where sample.end?.x == 20: events.append("armed")
            case .focus(42, "main", true, 10): events.append("focus")
            case let .measured(42, observation) where observation.selection == key.selection: events.append("measured")
            case .stopped("focus"): events.append("stopped")
            case nil: events.append("closed")
            default: events.append("wrong")
            }
        }
        let ready = try JSONEncoder().encode(Reply.ready(11, 22))
        try writer.write(contentsOf: ready.prefix(3))
        try writer.write(contentsOf: ready.dropFirst(3) + Data([10]))
        try send(Reply.startup(foreground), to: writer)
        try send(Reply.armed(42, point), to: writer)
        try send(Reply.focus(42, "main", true, 10), to: writer)
        try send(Reply.measured(42, key), to: writer)
        try send(Reply.stopped("focus"), to: writer)
        try writer.write(contentsOf: Data("broken\n".utf8))
        try writer.close()
        for _ in 0..<100 where events.last != "closed" { try await Task.sleep(for: .milliseconds(10)) }
        try check(events == ["ready", "startup", "armed", "focus", "measured", "stopped", "closed"])
        print("PASS ordered reports, interruption and malformed pipe shutdown")
    }
}
