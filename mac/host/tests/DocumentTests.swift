import Foundation
import CoreGraphics
import Synchronization

// Move time forward only when the driver polls. A stalled CI worker
// cannot consume the simulated window's focus budget.
private final class FocusClock: Clock {
    private let instant = Mutex(ContinuousClock.now)
    var now: ContinuousClock.Instant { instant.withLock { $0 } }
    var minimumResolution: Duration { .nanoseconds(1) }

    func sleep(until deadline: ContinuousClock.Instant, tolerance: Duration?) async throws {
        try Task.checkCancellation()
        instant.withLock { $0 = max($0, deadline) }
    }
}

// A two-window AX tree. Read and write counters detect attempts before
// window, role and focus checks. No NSApplication or live AX objects.
private final class FakeDocument: DocumentTree, TextLayout {
    enum Role { case area, secure, popup, combo, button, menu, unknown, checkbox, radio }
    var checked = false, toggles = true
    let window = 1
    var main = 1, focused = 1, field = 10, hitID = 10
    var role = Role.area
    var front = false, activateOnMain = false, mainMovesFocus = true
    var confirmSelection = true, writes = [String](), reads = 0
    var selected = NSRange(location: 1, length: 0)
    var scroller = VerticalBar(value: 0.5, low: 0, high: 1, document: 1100, viewport: 100)
    var scrollMoves = true, value = 0.5
    var sheet = false
    func sheetFree() -> Bool { !sheet }
    var missing: InputReason?
    func validateWindow() throws { if front { throw InputReason.front } }
    var readError = false
    func mainWindow() throws -> Int? {
        if readError { throw InputReason.axread }
        return missing == .main ? nil : main
    }
    var delay = 0
    func focusedWindow() -> Int? {
        if delay > 0 { delay -= 1; return 2 }
        return missing == .focuswindow ? nil : focused
    }
    func focusedElement() -> Int? { missing == .focuselement ? nil : field }
    func windowOf(_ node: Int) -> Int? { node < 20 ? 1 : 2 }
    func hit(_ point: CGPoint) -> Int? { main != window || point.x > 80 ? 20 : hitID }
    func editable(_ node: Int) -> Bool { role == .area }
    var writable = true
    func canType(_ node: Int) -> Bool { writable }
    func toggleState(_ node: Int) -> Bool? { role == .checkbox || role == .radio ? checked : nil }
    func radio(_ node: Int) -> Bool { role == .radio }
    func press(_ node: Int) { writes.append("press"); if toggles { checked.toggle() } }
    func setMain() {
        writes.append("main")
        main = window
        front = activateOnMain
        if mainMovesFocus { focused = window; field = 10 }
    }
    func focus(_ node: Int) { writes.append("focus"); field = node }
    func layout(_ node: Int) -> FakeDocument? { reads += 1; return self }
    func selection(_ node: Int) -> NSRange? { reads += 1; return selected }
    func select(_ node: Int, _ range: NSRange) {
        writes.append("select")
        if confirmSelection { selected = range }
    }
    func replace(_ node: Int, _ text: String) { writes.append("edit") }
    var bar = true
    var top: CGFloat = 0, textY: CGFloat = 0
    func viewport(_ node: Int) -> (frame: CGRect, document: Double)? {
        (CGRect(x: 0, y: top, width: 100, height: scroller.viewport), scroller.document)
    }
    func verticalBar(_ node: Int) -> (Int, VerticalBar)? { bar ? (12, scroller) : nil }
    func setValue(_ bar: Int, _ next: Double) { writes.append("scroll"); if scrollMoves { textY -= (next - value) * (scroller.document - scroller.viewport); value = next } }
    func barValue(_ bar: Int) -> Double? { value }
    let count = 6
    func string(_ r: NSRange) -> String? { ("abcdef" as NSString).substring(with: r) }
    func glyph(_ index: Int) -> NSRange? { NSRange(location: index, length: 1) }
    func glyph(at point: CGPoint) -> NSRange? { glyph(Int(point.x / 10)) }
    func bounds(_ r: NSRange) -> CGRect? { CGRect(x: r.location * 10, y: Int(textY.rounded()), width: r.length * 10, height: 15) }
    func line(_ index: Int) -> Int? { 0 }
    func span(_ line: Int) -> NSRange? { NSRange(location: 0, length: count) }
}

extension MenuTests {
    static func documentChecks() async throws {
        var tree = FakeDocument()
        var trace = TypingTrace()
        func diagnosis() throws -> InputReason? {
            trace = TypingTrace()
            do { try tree.checkTyping(trace: trace); return nil }
            catch let why as InputReason { return why }
        }
        try check(diagnosis() == nil && tree.writes.isEmpty)
        let ready = trace.line(nil)
        try check(ready.utf8.count < 480 && !ready.contains("abcdef"))
        for step in ["validate", "main", "focuswindow", "focuselement", "field", "layout",
                     "selection", "writable", "recheck", "final"] {
            try check(ready.contains(" " + step + "_ms="))
        }
        for why in [InputReason.main, .focuswindow, .focuselement] {
            tree = FakeDocument()
            tree.missing = why
            try check(diagnosis() == why && tree.writes.isEmpty && tree.reads == 0)
            let line = trace.line(why)
            for key in [InputReason.main, .focuswindow, .focuselement] {
                try check(line.contains(" " + key.rawValue + (key == why ? "=missing " : "=value ")))
            }
        }
        tree.readError = true
        try check(diagnosis() == .axread && tree.writes.isEmpty && tree.reads == 0)
        let failed = trace.line(.axread)
        try check(failed.contains(" main=error ") && failed.contains(" focuswindow=value ") &&
                  failed.contains(" focuselement=missing ") && !failed.contains(" layout_ms="))
        tree = FakeDocument()
        tree.main = 2
        try check(diagnosis() == .othermain && tree.writes.isEmpty)
        try check(trace.line(.othermain).contains(" main=value "))
        tree.main = 1
        tree.focused = 2
        try check(diagnosis() == .otherwindow && tree.writes.isEmpty)
        tree.focused = 1
        tree.field = 20
        try check(diagnosis() == .elementwindow && tree.writes.isEmpty)
        tree = FakeDocument()
        tree.role = .secure
        try check(diagnosis() == .control && tree.reads == 0 && tree.writes.isEmpty)
        tree.role = .area
        tree.sheet = true
        try check(diagnosis() == .sheet && tree.reads == 0 && tree.writes.isEmpty)
        try check(!trace.line(.sheet).contains(" main="))
        tree.sheet = false
        tree.writable = false
        try check(diagnosis() == .readonly && tree.writes.isEmpty)
        print("PASS read-only typing timings, independent AX answers, conflicting focus, sheet and protected controls")
        tree = FakeDocument()
        let key = DocumentAction.key(TextKey(0, letter: 0, held: 0, text: "É")!)
        let p = CGPoint(x: 21, y: 5), click = DocumentAction.click(p, p)
        let clock = FocusClock()
        @MainActor func outcome(_ action: DocumentAction) async throws -> InputOutcome {
            do { _ = try await tree.apply(action, anchor: nil, clock: clock); return .passed }
            catch let error as InputReason { return error.outcome }
            catch let error as InputOutcome { return error }
        }
        tree.main = 2
        tree.field = 20
        tree.focused = 2
        try check(await outcome(key) == .passed && tree.writes == ["main", "edit"])
        tree = FakeDocument()
        tree.main = 2
        tree.activateOnMain = true
        try check(await outcome(key) == .denied && tree.writes == ["main"])
        tree = FakeDocument()
        tree.main = 2
        tree.field = 20
        tree.mainMovesFocus = false
        try check(await outcome(key) == .denied && tree.writes == ["main"])
        tree = FakeDocument()
        tree.front = true
        try check(await outcome(key) == .denied && tree.writes.isEmpty && tree.reads == 0)
        tree = FakeDocument()
        tree.sheet = true
        tree.main = 2
        try check(await outcome(key) == .unsupported)
        try check(await outcome(click) == .unsupported)
        try check(await outcome(.scroll(p, 1)) == .unsupported)
        try check(tree.writes.isEmpty && tree.reads == 0)
        print("PASS a sheet blocks edits, clicks and scrolling before AXMain")
        print("PASS background AXMain only, foreground or mismatched focus denies edits")
        tree = FakeDocument()
        tree.main = 2
        tree.delay = 3
        let start = clock.now
        try check(await outcome(click) == .passed && tree.writes == ["main", "select"])
        try check(start.duration(to: clock.now) == .milliseconds(30))
        tree = FakeDocument()
        tree.main = 2
        tree.delay = 100
        let timeout = clock.now
        try check(await outcome(click) == .denied && tree.writes == ["main"])
        try check(timeout.duration(to: clock.now) == .milliseconds(100))
        print("PASS focus settles after three polls or times out without editing")
        for role in [FakeDocument.Role.secure, .popup, .button, .menu, .combo, .unknown] {
            tree = FakeDocument()
            tree.role = role
            try check(await outcome(click) == .unsupported)
            try check(await outcome(key) == .unsupported)
            try check(tree.writes.isEmpty && tree.reads == 0)
        }
        tree = FakeDocument()
        tree.hitID = 11
        try check(await outcome(click) == .passed && tree.writes == ["focus", "select"] && tree.selected.location == 2)
        tree.writes.removeAll()
        try check(await outcome(.click(p, CGPoint(x: 89, y: 5))) == .unsupported && tree.writes.isEmpty)
        tree.confirmSelection = false
        let erase = DocumentAction.key(TextKey(51, letter: 0, held: 0, text: "")!)
        try check(await outcome(erase) == .dropped && tree.writes == ["select"])
        print("PASS secure and menu controls unread, text click and selection readback before deletion")
        for role in [FakeDocument.Role.checkbox, .radio] {
            tree = FakeDocument()
            tree.role = role
            try check(await outcome(click) == .passed && tree.checked)
            tree.toggles = false
            if role == .radio {
                try check(await outcome(click) == .passed && tree.writes == ["press"])
            } else {
                try check(await outcome(click) == .unsupported && tree.writes == ["press", "press"])
            }
        }
        print("PASS toggle readback and no redundant radio press")
        tree = FakeDocument()
        let scroll = DocumentAction.scroll(p, 100)
        try check(await outcome(scroll) == .passed && abs(tree.value - 0.6) < 0.001)
        tree.scrollMoves = false
        tree.scroller = VerticalBar(value: tree.value, low: 0, high: 1, document: 1100, viewport: 100)
        try check(await outcome(scroll) == .unsupported)
        tree.scroller = VerticalBar(value: 0.5, low: 0, high: 1, document: 100, viewport: 100)
        tree.bar = false
        try check(await outcome(scroll) == .passed && tree.writes.count == 2)
        tree.scroller = VerticalBar(value: 1, low: 0, high: 1, document: 1100, viewport: 100)
        try check(await outcome(scroll) == .unsupported)
        tree.bar = true
        tree.main = 2
        try check(await outcome(scroll) == .passed && tree.writes == ["scroll", "scroll", "main"])
        tree = FakeDocument()
        tree.textY = 110
        let revealed = try await tree.apply(key, anchor: nil)
        try check(revealed.caret == CGRect(x: 10, y: 85, width: 0, height: 15))
        try check(tree.writes == ["edit", "scroll"])
        tree = FakeDocument()
        tree.textY = -20
        tree.scrollMoves = false
        let missed = try await tree.apply(key, anchor: nil)
        try check(missed.caret == nil && tree.writes == ["edit", "scroll"])
        tree = FakeDocument()
        let drag = try await tree.apply(.click(p, CGPoint(x: 45, y: 5)), anchor: nil)
        try check(drag.caret == nil && tree.selected.length > 0)
        tree = FakeDocument()
        tree.scrollMoves = false
        let tiny = try await tree.apply(.scroll(p, 0.25), anchor: nil)
        try check(tiny.caret?.height == 15 && tree.writes == ["scroll"])
        print("PASS reveal caret, preserve successful edit if scroll fails, no caret on selection")
        print("PASS covered window, delayed focus, scroll limits, missing bar and movement readback")
    }
}
