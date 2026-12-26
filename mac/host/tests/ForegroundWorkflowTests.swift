import Foundation

// Invented controls and state only. No target app, AX lookup, event
// source, clipboard, file access or Apple input method is involved.
@MainActor private final class WorkflowPort: ForegroundPort {
    enum Field { case page, location, draft, editor, find }
    enum Surface { case field, marked, filePanel, menu(InputWindow) }
    let doubleClickInterval: TimeInterval = 0.5
    let viewer: ActorID
    var field = Field.page
    var surface = Surface.field
    var front: InputWindow
    var changedField = false
    var requests = 0
    var menuChoices = 0
    var selections = 0
    var commits = [[UInt8]]()
    var accept = true

    init(_ window: InputWindow, _ actor: ActorID) {
        front = window
        viewer = actor
    }

    func permits(_ app: SharedApp) -> Bool { app.bundle.hasPrefix("fixture.") }
    func identifiesPerson(_ actor: ActorID) -> Bool { viewer == actor }
    func requestFront(_ window: InputWindow, at point: CGPoint, ready: @escaping @MainActor () -> Void) {
        requests += 1
        front = window
        ready()
    }
    func cancelSelection(in window: InputWindow) { preconditionFailure() }

    func check(_ window: InputWindow, action: ForegroundAction) -> WindowTurn.Evidence {
        switch surface {
        case .filePanel: return .blocked(.overlay)
        case .marked: return .blocked(.unknownControl)
        case .menu(let child):
            guard case .click(_, 0, _) = action else { return .blocked(.unknownControl) }
            return .attached(parent: front, surface: child)
        case .field: break
        }
        if case .click = action { return .front(front) }
        if changedField { return .blocked(.lostFocus) }
        switch action {
        case .shortcut(.location) where field == .page: break
        case .shortcut(.find) where field == .editor || field == .page: break
        case .key(let key):
            switch key.action {
            case .insert, .all: break
            default: return .blocked(.unknownControl)
            }
        default: return .blocked(.unknownControl)
        }
        return .front(front)
    }

    func apply(_ action: ForegroundAction, in window: InputWindow) -> Bool {
        guard accept else { return false }
        switch action {
        case .click:
            if window.popupParent != nil { menuChoices += 1 }
            else { changedField = false }
        case .shortcut(let command):
            field = command == .location ? .location : .find
            changedField = true
        case .key(let key):
            switch key.action {
            case .insert(let value): commits.append(Array(value.utf8))
            case .all: selections += 1
            default: preconditionFailure()
            }
        default: preconditionFailure()
        }
        return true
    }
}

extension MenuTests {
    static func workflowChecks() throws {
        let human = ActorID(cursor: 3, who: 1)
        func fixture(_ id: UInt32) -> InputWindow {
            let app = SharedApp(bundle: "fixture.\(id)", name: "Fake", path: "/fake", requirement: Data())
            return InputWindow(id: id, number: id, owner: WindowOwner(app: id, pid: Int32(id), launched: .distantPast),
                               app: app, size: CGSize(width: 200, height: 100), geometry: 1)
        }
        let browser = fixture(1), mail = fixture(2), editor = fixture(3)
        var menu = InputWindow(id: 4, number: 4, owner: editor.owner, app: editor.app, size: editor.size, geometry: 1)
        menu.popupParent = editor.id
        var foreign = fixture(5)
        foreign.popupParent = editor.id
        let windows = [browser, mail, editor, menu, foreign]
        let port = WorkflowPort(browser, human)
        var outcomes = [UInt32: InputOutcome]()
        var n: UInt32 = 0
        let queue = InputQueue(driver: NoDocuments(), history: WindowHistory(), now: { 1 },
                               target: { id in windows.first { $0.id == id } },
                               notify: { _, _ in }, caret: { _, _ in }) { _, sequence, result in
            precondition(outcomes.updateValue(result, forKey: sequence) == nil)
        }
        queue.foreground.setLocally(port)
        func click(_ target: InputWindow, expect: InputOutcome = .passed) throws {
            let p = Location(x: 10, y: 12, geometry: target.geometry, held: 0)
            queue.receive(target.id, .focus(human, true))
            queue.receive(target.id, .button(human, n + 1, p, 0, true))
            queue.receive(target.id, .button(human, n + 2, p, 0, false))
            n += 2
            try check(outcomes[n - 1] == expect && outcomes[n] == expect)
        }
        func key(_ target: InputWindow, _ text: String = "", code: UInt16 = 0xffff, letter: UInt32 = 0,
                 held: UInt8 = 0, down: Bool = true, repeated: Bool = false,
                 expect: InputOutcome = .passed, line: Int = #line) throws {
            n += 1
            queue.receive(target.id, .key(human, n, code, letter, down, repeated, held, text))
            try check(outcomes[n] == expect, line: line)
        }

        try click(browser)
        // A different physical key makes L in the viewer's layout.
        try key(browser, code: 3, letter: 108, held: 8)
        try check(port.field == .location)
        try key(browser, "discard", expect: .denied)
        try click(browser)
        try key(browser, "example")
        try key(browser, code: 36, expect: .denied) // no navigation
        port.field = .draft
        try click(mail)
        try key(mail, code: 0, letter: 97, held: 8)
        try key(mail, code: 0, letter: 97, held: 8, down: false)
        try check(port.selections == 1)
        try key(mail, code: 36, held: 9, expect: .unsupported) // no Send
        try key(mail, code: 31, letter: 111, held: 8, expect: .unsupported) // no Open
        try key(mail, code: 37, letter: 108, held: 8, expect: .denied)
        try check(port.field == .draft)

        port.field = .editor
        try click(editor)
        try key(editor, code: 37, letter: 102, held: 8)
        try check(port.field == .find)
        try key(editor, code: 37, letter: 102, held: 8, repeated: true, expect: .unsupported)
        try key(editor, code: 3, letter: 0, held: 8, expect: .unsupported)
        try key(editor, "discard", expect: .denied)
        try click(editor)
        let values = ["e\u{301}", "é", "日本語", "مرحبا", "👩🏽‍💻"]
        for value in values {
            try key(editor, value)
            try key(editor, value, down: false)
        }
        try key(editor, "à", repeated: true)
        try key(editor, "line\nbreak", expect: .unsupported)
        try check(port.commits == (["example"] + values + ["à"]).map { Array($0.utf8) })
        let before = port.commits
        for overlay in [WorkflowPort.Surface.marked, .filePanel] {
            port.surface = overlay
            try key(editor, "discard", expect: .denied)
            port.surface = .field
            try key(editor, "discard", expect: .denied)
            try click(editor)
        }
        let requests = port.requests
        port.surface = .menu(menu)
        try click(menu)
        port.surface = .menu(foreign)
        try click(foreign, expect: .denied)
        try check(port.menuChoices == 1 && port.requests == requests)
        port.surface = .field
        try click(editor)
        port.accept = false
        try key(editor, "uncertain", expect: .dropped)
        port.accept = true
        try key(editor, "discard", expect: .denied)
        try check(port.commits == before && outcomes.count == Int(n))
        print("PASS simulated shortcuts, field changes, committed Unicode, marked text, menu and file panel, \(n) unique results")
    }
}
