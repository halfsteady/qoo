import Foundation
import CoreGraphics

struct InputWindow: Sendable, Equatable {
    // Temporary scope for the supervised host. The selected app is
    // separately checked against its launch and signing requirement.
    static func eligible(_ app: SharedApp) -> Bool {
        app.bundle == "com.apple.TextEdit" && app.path == "/System/Applications/TextEdit.app"
    }

    let id: UInt32
    let number: UInt32
    let owner: WindowOwner
    let app: SharedApp
    let size: CGSize
    let geometry: UInt32
    #if QOO_FOREGROUND
    var popupParent: UInt32?
    #endif
}

enum InputOutcome: UInt8, Error { case passed, denied, stale, unsupported, dropped }

enum DocumentAction: Sendable {
    case key(TextKey)
    case click(CGPoint, CGPoint)
    case scroll(CGPoint, Double)

    func screenPoints(origin: CGPoint) -> Self {
        func convert(_ point: CGPoint) -> CGPoint { CGPoint(x: point.x + origin.x, y: point.y + origin.y) }
        switch self {
        case .click(let a, let b): return .click(convert(a), convert(b))
        case .scroll(let point, let dy): return .scroll(convert(point), dy)
        case .key: return self
        }
    }
}

struct SelectionAnchor: Sendable {
    let selection: NSRange
    let index: Int
}

struct DocumentRequest: Sendable {
    let target: InputWindow
    let action: DocumentAction
    let deadline: ContinuousClock.Instant
}

struct DocumentResult: Sendable {
    var anchor: SelectionAnchor?
    var caret: CGRect?
}

protocol DocumentDriver: Sendable {
    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> DocumentResult
}

struct VerticalBar {
    let value, low, high, document, viewport: Double
    func goal(_ points: Double) -> Double? {
        guard [value, low, high, document, viewport, points].allSatisfy(\.isFinite),
              high > low, (low...high).contains(value), viewport > 0, document > viewport else { return nil }
        let next = min(high, max(low, value + points / (document - viewport) * (high - low)))
        return next
    }
}

// This protocol is also the fake AX tree boundary. Element identifiers
// never come from a viewer. Only a document text area is editable.
protocol DocumentTree {
    associatedtype Node: Equatable
    associatedtype Layout: TextLayout
    var window: Node { get }
    func validateWindow() throws
    func sheetFree() throws -> Bool
    func mainWindow() throws -> Node?
    func focusedWindow() throws -> Node?
    func focusedElement() throws -> Node?
    func windowOf(_ node: Node) -> Node?
    func hit(_ point: CGPoint) -> Node?
    func editable(_ node: Node) -> Bool
    func canType(_ node: Node) -> Bool
    func toggleState(_ node: Node) -> Bool?
    func radio(_ node: Node) -> Bool
    func press(_ node: Node) throws
    func setMain() throws
    func focus(_ node: Node) throws
    func layout(_ node: Node) -> Layout?
    func selection(_ node: Node) -> NSRange?
    func select(_ node: Node, _ range: NSRange) throws
    func replace(_ node: Node, _ text: String) throws
    func viewport(_ node: Node) -> (frame: CGRect, document: Double)?
    func verticalBar(_ node: Node) -> (Node, VerticalBar)?
    func setValue(_ bar: Node, _ value: Double) throws
    func barValue(_ bar: Node) -> Double?
}

extension DocumentTree {
    private func validate() throws {
        try validateWindow()
        guard try sheetFree() else { throw InputReason.sheet }
    }

    private func current() throws -> Node {
        try verified(mainWindow, focusedWindow, focusedElement)
    }

    private func verified(_ mainWindow: () throws -> Node?, _ focusedWindow: () throws -> Node?,
                          _ focusedElement: () throws -> Node?) throws -> Node {
        guard let main = try mainWindow() else { throw InputReason.main }
        guard main == window else { throw InputReason.othermain }
        guard let focused = try focusedWindow() else { throw InputReason.focuswindow }
        guard focused == window else { throw InputReason.otherwindow }
        guard let field = try focusedElement() else { throw InputReason.focuselement }
        guard windowOf(field) == window else { throw InputReason.elementwindow }
        return field
    }

    // No AXMain, focus, selection or text writes. A positive result is
    // evidence about this instant only and never grants a viewer access.
    func checkTyping(trace: TypingTrace) throws {
        trace.begin(.validate)
        try validate()
        let main = trace.read(.main, mainWindow)
        let focused = trace.read(.focuswindow, focusedWindow)
        let element = trace.read(.focuselement, focusedElement)
        trace.begin(.field)
        let field = try verified(main.get, focused.get, element.get)
        guard editable(field) else { throw InputReason.control }
        trace.begin(.layout)
        guard let page = layout(field) else { throw InputReason.layout }
        trace.begin(.selection)
        guard let range = selection(field), page.valid(range) else { throw InputReason.selection }
        trace.begin(.writable)
        guard canType(field) else { throw InputReason.readonly }
        trace.begin(.recheck)
        guard try current() == field else { throw InputReason.otherfield }
        trace.begin(.final)
        try validate()
    }

    private func text(at point: CGPoint) throws -> Node {
        guard let field = hit(point), editable(field), windowOf(field) == window
        else { throw InputReason.hit }
        return field
    }

    private func scroll(_ field: Node, by points: Double) throws {
        guard let view = viewport(field), view.frame.height > 0, view.document > 0,
              view.frame.height.isFinite, view.document.isFinite else { throw InputReason.scroll }
        if view.document <= view.frame.height { return }
        guard let (bar, metrics) = verticalBar(field), windowOf(bar) == window,
              let goal = metrics.goal(points) else { throw InputReason.scroll }
        if goal == metrics.value { return }
        guard try mainWindow() == window, windowOf(field) == window, editable(field) else { throw InputReason.changed }
        try validate()
        try setValue(bar, goal)
        guard let result = barValue(bar), (metrics.low...metrics.high).contains(result),
              (goal - metrics.value) * (result - metrics.value) > 0 ||
              (result == metrics.value && abs(points) < 1) else { throw InputReason.scroll }
    }

    // Never turn a completed edit into a failure because its caret cannot
    // be located or revealed. A scroll may change the coordinates.
    private func caret(_ field: Node, anchor: Int?, reveal: Bool) throws -> CGRect? {
        guard try current() == field, editable(field), let page = layout(field),
              let r = selection(field), page.valid(r), let view = viewport(field)?.frame,
              !view.isEmpty else { return nil }
        let tip = anchor == NSMaxRange(r) ? r.location : NSMaxRange(r)
        guard let box = page.caretBox(tip) else { return nil }
        let delta = box.minY < view.minY ? box.minY - view.minY : max(0, box.maxY - view.maxY)
        if reveal && delta != 0 {
            guard try current() == field, selection(field) == r else { return nil }
            try scroll(field, by: delta)
            return try caret(field, anchor: anchor, reveal: false)
        }
        guard r.length == 0, box.minX >= view.minX, box.minX <= view.maxX else { return nil }
        let y = max(view.minY, box.minY), bottom = min(view.maxY, box.maxY)
        guard bottom > y, try current() == field, selection(field) == r else { return nil }
        try validate()
        return CGRect(x: box.minX, y: y, width: 0, height: bottom - y)
    }

    // AXMain can settle asynchronously. Write exactly once, then wait only
    // for readback, on the driver's executor. Hit testing before this can
    // return a different TextEdit document covering our target.
    func apply<C: Clock>(_ action: DocumentAction, anchor: SelectionAnchor?, clock: C = ContinuousClock(),
                         isolation: isolated (any Actor)? = #isolation) async throws -> DocumentResult where C.Duration == Duration {
        try validate()
        guard let main = try mainWindow() else { throw InputReason.main }
        if main != window {
            try validate()
            try setMain()
            let until = clock.now.advanced(by: .milliseconds(100))
            while clock.now < until && (try? current()) == nil {
                try await clock.sleep(for: .milliseconds(10))
            }
            try validate()
        }
        var field = try current()
        func unchangedCaret() -> DocumentResult {
            DocumentResult(caret: try? caret(field, anchor: nil, reveal: false))
        }
        if case let .scroll(point, points) = action {
            let target = try text(at: point)
            try scroll(target, by: points)
            return unchangedCaret()
        }
        var clicked: Node?
        var toggle: Bool?
        if case let .click(start, end) = action {
            guard let node = hit(start), windowOf(node) == window, hit(end) == node else { throw InputReason.hit }
            if !editable(node) {
                guard abs(start.x - end.x) <= 3, abs(start.y - end.y) <= 3,
                      let state = toggleState(node) else { throw InputReason.control }
                toggle = state
            }
            clicked = node
        }
        if let clicked, let toggle, case let .click(start, end) = action {
            guard hit(start) == clicked, hit(end) == clicked, toggleState(clicked) == toggle else { throw InputReason.changed }
            try validate()
            if toggle && radio(clicked) { return unchangedCaret() }
            try press(clicked)
            guard toggleState(clicked) == !toggle else { throw InputReason.write }
            return unchangedCaret()
        }
        if let clicked, clicked != field {
            try validate()
            try focus(clicked)
            try validate()
            field = try current()
            guard field == clicked else { throw InputReason.otherfield }
        }
        guard editable(field) else { throw InputReason.control }
        guard let page = layout(field) else { throw InputReason.layout }
        guard let initial = selection(field), page.valid(initial) else { throw InputReason.selection }
        let change: TextChange
        switch action {
        case .key(let key):
            let fixed = anchor?.selection == initial ? anchor?.index : nil
            guard let plan = page.change(key, selection: initial, anchor: fixed, multiline: true)
            else { throw InputReason.key }
            change = plan
        case let .click(start, end):
            guard try text(at: start) == field, try text(at: end) == field,
                  let a = page.caret(at: start), let b = page.caret(at: end) else { throw InputReason.caret }
            change = TextChange(selection: NSRange(location: min(a, b), length: abs(a - b)), anchor: a)
        case .scroll: throw InputReason.scroll
        }

        func recheck(_ expected: NSRange) throws {
            guard try current() == field, editable(field), layout(field)?.count == page.count,
                  selection(field) == expected else { throw InputReason.readback }
            try validate()
        }
        try recheck(initial)
        if change.selection != initial {
            try select(field, change.selection)
            try recheck(change.selection)
        }
        if let replacement = change.replacement {
            try replace(field, replacement)
        }
        let saved = change.anchor.map { SelectionAnchor(selection: change.selection, index: $0) }
        let reveal: Bool
        if case .key = action { reveal = true } else { reveal = false }
        return DocumentResult(anchor: saved, caret: try? caret(field, anchor: change.anchor, reveal: reveal))
    }
}
