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

protocol DocumentDriver: Sendable {
    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> SelectionAnchor?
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
    func validate() throws
    func mainWindow() -> Node?
    func focusedWindow() -> Node?
    func focusedElement() -> Node?
    func windowOf(_ node: Node) -> Node?
    func hit(_ point: CGPoint) -> Node?
    func editable(_ node: Node) -> Bool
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
    private func current() throws -> Node {
        guard mainWindow() == window, focusedWindow() == window, let field = focusedElement(),
              windowOf(field) == window else { throw InputOutcome.denied }
        return field
    }

    private func text(at point: CGPoint) throws -> Node {
        guard let field = hit(point), editable(field), windowOf(field) == window
        else { throw InputOutcome.unsupported }
        return field
    }

    private func scroll(_ field: Node, by points: Double) throws {
        guard let view = viewport(field), view.frame.height > 0, view.document > 0,
              view.frame.height.isFinite, view.document.isFinite else { throw InputOutcome.unsupported }
        if view.document <= view.frame.height { return }
        guard let (bar, metrics) = verticalBar(field), windowOf(bar) == window,
              let goal = metrics.goal(points) else { throw InputOutcome.unsupported }
        if goal == metrics.value { return }
        guard mainWindow() == window, windowOf(field) == window, editable(field) else { throw InputOutcome.dropped }
        try validate()
        try setValue(bar, goal)
        guard let result = barValue(bar), (metrics.low...metrics.high).contains(result),
              (goal - metrics.value) * (result - metrics.value) > 0 else { throw InputOutcome.unsupported }
    }

    // AXMain can settle asynchronously. Write exactly once, then wait only
    // for readback, on the driver's executor. Hit testing before this can
    // return a different TextEdit document covering our target.
    func apply(_ action: DocumentAction, anchor: SelectionAnchor?,
               isolation: isolated (any Actor)? = #isolation) async throws -> SelectionAnchor? {
        try validate()
        guard let main = mainWindow() else { throw InputOutcome.denied }
        if main != window {
            try validate()
            try setMain()
            let until = ContinuousClock.now + .milliseconds(100)
            while .now < until && (try? current()) == nil {
                try await Task.sleep(for: .milliseconds(10))
            }
            try validate()
        }
        var field = try current()
        if case let .scroll(point, points) = action {
            let target = try text(at: point)
            try scroll(target, by: points)
            return nil
        }
        var clicked: Node?
        var toggle: Bool?
        if case let .click(start, end) = action {
            guard let node = hit(start), windowOf(node) == window, hit(end) == node else { throw InputOutcome.unsupported }
            if !editable(node) {
                guard abs(start.x - end.x) <= 3, abs(start.y - end.y) <= 3,
                      let state = toggleState(node) else { throw InputOutcome.unsupported }
                toggle = state
            }
            clicked = node
        }
        if let clicked, let toggle, case let .click(start, end) = action {
            guard hit(start) == clicked, hit(end) == clicked, toggleState(clicked) == toggle else { throw InputOutcome.dropped }
            try validate()
            if toggle && radio(clicked) { return nil }
            try press(clicked)
            guard toggleState(clicked) == !toggle else { throw InputOutcome.unsupported }
            return nil
        }
        if let clicked, clicked != field {
            try validate()
            try focus(clicked)
            try validate()
            field = try current()
            guard field == clicked else { throw InputOutcome.denied }
        }
        guard editable(field), let page = layout(field), let initial = selection(field),
              page.valid(initial) else { throw InputOutcome.unsupported }
        let change: TextChange
        switch action {
        case .key(let key):
            let fixed = anchor?.selection == initial ? anchor?.index : nil
            guard let plan = page.change(key, selection: initial, anchor: fixed, multiline: true)
            else { throw InputOutcome.unsupported }
            change = plan
        case let .click(start, end):
            guard try text(at: start) == field, try text(at: end) == field,
                  let a = page.caret(at: start), let b = page.caret(at: end) else { throw InputOutcome.unsupported }
            change = TextChange(selection: NSRange(location: min(a, b), length: abs(a - b)), anchor: a)
        case .scroll: throw InputOutcome.unsupported
        }

        func recheck(_ expected: NSRange) throws {
            guard try current() == field, editable(field), layout(field)?.count == page.count,
                  selection(field) == expected else { throw InputOutcome.dropped }
            try validate()
        }
        try recheck(initial)
        if change.selection != initial {
            try select(field, change.selection)
            try recheck(change.selection)
        }
        if let replacement = change.replacement {
            try replace(field, replacement)
            return nil
        }
        return change.anchor.map { SelectionAnchor(selection: change.selection, index: $0) }
    }
}
