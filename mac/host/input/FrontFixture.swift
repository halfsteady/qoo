import AppKit
import SwiftUI

private let sampleLine = "one example three"
private let samplePage = String(repeating: sampleLine + "\n", count: 40)

private struct SampleEditor: View {
    @Binding var text: String
    var body: some View { TextEditor(text: $text).font(.system(size: 16, design: .monospaced)) }
}

// This process observes only its own disposable editor. It never posts input.
@MainActor final class FrontFixture: NSObject, NSWindowDelegate {
    private let window: NSWindow
    private var value = samplePage
    private var editor: NSTextView?
    private var monitor: Any?
    private var tag: Int64 = 0
    private var step: FrontStep?
    private var received = false, unexpected = false, menuOpened = false
    private var baseline: (String, NSRange, CGFloat)?
    private var editorY: CGFloat { editor?.enclosingScrollView?.contentView.bounds.minY ?? 0 }

    init(second: Bool) {
        window = testWindow(second ? "Example B" : "Example A", 360, 340)
        super.init()
        let area = NSScreen.screens[0].visibleFrame
        window.setFrameOrigin(NSPoint(x: area.midX + (second ? 8 : -368), y: area.midY - 180))
        window.delegate = self
    }

    func run(swift: Bool) {
        guard parent != nil else { exit(2) }
        let bounds = NSRect(x: 12, y: 12, width: 336, height: 316)
        if swift {
            let binding = Binding<String>(get: { [weak self] in self?.value ?? "" },
                                          set: { [weak self] in self?.value = $0 })
            let host = NSHostingView(rootView: SampleEditor(text: binding))
            host.frame = bounds
            window.contentView?.addSubview(host)
        } else {
            let scroll = NSTextView.scrollableTextView()
            scroll.frame = bounds
            guard let text = scroll.documentView as? NSTextView else { exit(2) }
            text.isRichText = false
            text.font = .monospacedSystemFont(ofSize: 16, weight: .regular)
            text.string = samplePage
            window.contentView?.addSubview(scroll)
        }
        let bar = NSMenu()
        bar.addItem(withTitle: "Example", action: nil, keyEquivalent: "").submenu = NSMenu()
        let edit = bar.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        edit.submenu = NSMenu(title: "Edit")
        edit.submenu?.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = bar
        NotificationCenter.default.addObserver(self, selector: #selector(menuBegan(_:)),
                                               name: NSMenu.didBeginTrackingNotification, object: nil)
        window.orderFrontRegardless()
        monitor = NSEvent.addLocalMonitorForEvents(matching: monitoredEvents) { [weak self] event in
            MainActor.assumeIsolated { self?.observe(event) }
            return event
        }
        receive(FrontCommand.self, from: .standardInput) { [weak self] command in
            guard let self, let command, self.parent != nil else { exit(0) }
            do { try send(self.handle(command), to: .standardOutput) }
            catch { exit(1) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 90) { exit(1) }
        NSApp.run()
    }

    private var parent: NSRunningApplication? {
        guard let app = NSRunningApplication(processIdentifier: getppid()),
              FixtureFocus.sameExecutable(app.executableURL, Bundle.main.executableURL) else { return nil }
        return app
    }

    func windowDidResignKey(_ notification: Notification) {
        if step != nil { unexpected = true }
    }
    func windowWillClose(_ notification: Notification) { exit(0) }
    func windowWillMove(_ notification: Notification) { exit(1) }

    @objc private func menuBegan(_ note: Notification) {
        guard let menu = note.object as? NSMenu else { return }
        if step == .rightClick { menuOpened = true } else { unexpected = true }
        menu.cancelTrackingWithoutAnimation()
    }

    private func observe(_ event: NSEvent) {
        guard tag > 0, event.cgEvent?.getIntegerValueField(.eventSourceUserData) == tag else {
            unexpected = true
            return
        }
        guard let step else { received = true; return }
        switch (step, event.type) {
        case (.click, .leftMouseDown), (.rightClick, .rightMouseDown), (.scroll, .scrollWheel),
             (.drag, .leftMouseDown), (.letter, .keyDown), (.selectAll, .keyDown): received = true
        case (.doubleClick, .leftMouseDown): if event.clickCount == 2 { received = true }
        default: break
        }
    }

    private func editors(_ view: NSView) -> [NSTextView] {
        if let text = view as? NSTextView { return [text] }
        return view.subviews.flatMap { editors($0) }
    }

    private func point(_ text: NSTextView, _ index: Int) -> CGPoint {
        let box = text.firstRect(forCharacterRange: NSRange(location: index, length: 1), actualRange: nil)
        return CGPoint(x: box.midX, y: NSScreen.screens[0].frame.maxY - box.midY)
    }

    private func handle(_ command: FrontCommand) throws -> FrontReading {
        window.contentView?.layoutSubtreeIfNeeded()
        if editor == nil, let root = window.contentView {
            let all = editors(root)
            if all.count == 1, all[0].string == samplePage { editor = all[0] }
        }
        guard let id = UInt32(exactly: window.windowNumber), id > 0, window.isVisible else { throw FrontReport.Stop.fixture }
        var result = FrontReading(window: id)
        switch command {
        case .activate:
            window.makeKeyAndOrderFront(nil)
            NSApp.activate()
        case .yieldToController:
            step = nil
            if let parent { NSApp.yieldActivation(to: parent) }
        case .status:
            if NSApp.isActive, window.isKeyWindow, let editor, window.firstResponder !== editor {
                window.makeFirstResponder(editor)
            }
        case .prepare(let trial, let token):
            guard let editor, window.firstResponder === editor else { throw FrontReport.Stop.fixture }
            step = trial
            tag = token
            received = false
            menuOpened = false
            editor.setSelectedRange(NSRange(location: 0, length: 0))
            editor.scrollRangeToVisible(NSRange(location: 0, length: 1))
            window.contentView?.layoutSubtreeIfNeeded()
            result.start = point(editor, trial == .drag ? 1 : 6)
            result.end = trial == .drag ? point(editor, 13) : result.start
            baseline = (editor.string, editor.selectedRange(), editorY)
        case .watch(let token):
            guard let editor else { throw FrontReport.Stop.fixture }
            step = nil
            tag = token
            received = false
            menuOpened = false
            baseline = (editor.string, editor.selectedRange(), editorY)
        case .read:
            guard let editor, let (original, before, y) = baseline else { throw FrontReport.Stop.fixture }
            let range = editor.selectedRange()
            let content = editor.string
            switch step {
            case .click: result.changed = (5...8).contains(range.location) && range.length == 0
            case .doubleClick: result.changed = range == NSRange(location: 4, length: 7)
            case .rightClick: result.changed = menuOpened
            case .scroll: result.changed = editorY > y + 1
            case .drag: result.changed = range.location <= 2 && range.length >= 10 && range.length <= 14
            case .letter: result.changed = content == "q" + original
            case .selectAll: result.changed = range == NSRange(location: 0, length: original.utf16.count)
            case nil: result.changed = content != original || range != before || editorY != y || menuOpened
            }
        }
        result.active = NSApp.isActive
        result.focused = window.isKeyWindow && editor != nil && window.firstResponder === editor
        result.received = received
        result.unexpected = unexpected
        return result
    }
}
