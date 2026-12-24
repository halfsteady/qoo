import Foundation
import CoreGraphics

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
    func validate() throws { if front { throw InputOutcome.denied } }
    func mainWindow() -> Int? { main }
    func focusedWindow() -> Int? { focused }
    func focusedElement() -> Int? { field }
    func windowOf(_ node: Int) -> Int? { node < 20 ? 1 : 2 }
    func hit(_ point: CGPoint) -> Int? { point.x > 80 ? 20 : hitID }
    func editable(_ node: Int) -> Bool { role == .area }
    func toggleState(_ node: Int) -> Bool? { role == .checkbox || role == .radio ? checked : nil }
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
    func verticalBar(_ node: Int) -> (Int, VerticalBar)? { (12, scroller) }
    func setValue(_ bar: Int, _ next: Double) { writes.append("scroll"); if scrollMoves { value = next } }
    func barValue(_ bar: Int) -> Double? { value }
    let count = 6
    func string(_ r: NSRange) -> String? { ("abcdef" as NSString).substring(with: r) }
    func glyph(_ index: Int) -> NSRange? { NSRange(location: index, length: 1) }
    func glyph(at point: CGPoint) -> NSRange? { glyph(Int(point.x / 10)) }
    func bounds(_ r: NSRange) -> CGRect? { CGRect(x: r.location * 10, y: 0, width: r.length * 10, height: 15) }
    func line(_ index: Int) -> Int? { 0 }
    func span(_ line: Int) -> NSRange? { NSRange(location: 0, length: count) }
}

extension MenuTests {
    static func documentChecks() throws {
        var tree = FakeDocument()
        let key = DocumentAction.key(TextKey(0, letter: 0, held: 0, text: "É")!)
        let p = CGPoint(x: 21, y: 5), click = DocumentAction.click(p, p)
        func outcome(_ action: DocumentAction) throws -> InputOutcome {
            do { _ = try tree.apply(action, anchor: nil); return .passed }
            catch let error as InputOutcome { return error }
        }
        tree.main = 2
        tree.field = 20
        tree.focused = 2
        try check(outcome(key) == .passed && tree.writes == ["main", "edit"])
        tree = FakeDocument()
        tree.main = 2
        tree.activateOnMain = true
        try check(outcome(key) == .denied && tree.writes == ["main"])
        tree = FakeDocument()
        tree.main = 2
        tree.field = 20
        tree.mainMovesFocus = false
        try check(outcome(key) == .denied && tree.writes == ["main"])
        tree = FakeDocument()
        tree.front = true
        try check(outcome(key) == .denied && tree.writes.isEmpty && tree.reads == 0)
        print("PASS background AXMain only, foreground or mismatched focus denies edits")
        for role in [FakeDocument.Role.secure, .popup, .button, .menu, .combo, .unknown] {
            tree = FakeDocument()
            tree.role = role
            try check(outcome(click) == .unsupported && outcome(key) == .unsupported)
            try check(tree.writes.isEmpty && tree.reads == 0)
        }
        tree = FakeDocument()
        tree.hitID = 11
        try check(outcome(click) == .passed && tree.writes == ["focus", "select"] && tree.selected.location == 2)
        tree.writes.removeAll()
        try check(outcome(.click(p, CGPoint(x: 89, y: 5))) == .unsupported && tree.writes.isEmpty)
        tree.confirmSelection = false
        let erase = DocumentAction.key(TextKey(51, letter: 0, held: 0, text: "")!)
        try check(outcome(erase) == .dropped && tree.writes == ["select"])
        print("PASS secure and menu controls unread, text click and selection readback before deletion")
        for role in [FakeDocument.Role.checkbox, .radio] {
            tree = FakeDocument()
            tree.role = role
            try check(outcome(click) == .passed && tree.checked)
            tree.toggles = false
            try check(outcome(click) == .unsupported && tree.writes == ["press", "press"])
        }
        print("PASS checkbox and radio require observed state change")
        tree = FakeDocument()
        let scroll = DocumentAction.scroll(p, 100)
        try check(outcome(scroll) == .passed && abs(tree.value - 0.6) < 0.001)
        tree.scrollMoves = false
        tree.scroller = VerticalBar(value: tree.value, low: 0, high: 1, document: 1100, viewport: 100)
        try check(outcome(scroll) == .unsupported)
        tree.scroller = VerticalBar(value: 0.5, low: 0, high: 1, document: 100, viewport: 100)
        try check(outcome(scroll) == .unsupported && tree.writes.count == 2)
        print("PASS vertical point conversion, missing extent and no observed movement refused")
    }
}
