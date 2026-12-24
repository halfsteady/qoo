import AppKit
import SwiftUI

private struct SwiftField: View {
    let control: Control
    @Binding var value: String
    let submitted: () -> Void
    @FocusState private var editing: Bool
    var body: some View {
        TextField(control.rawValue, text: $value)
            .textFieldStyle(.roundedBorder)
            .accessibilityIdentifier(control.identifier)
            .focused($editing)
            .onSubmit(submitted)
            .onAppear { if control == .first { editing = true } }
    }
}

@MainActor final class Target: NSObject, NSWindowDelegate, NSApplicationDelegate, NSMenuDelegate {
    private let main = testWindow("B — controls", 360, 300)
    private let other = testWindow("B — second window", 360, 88)
    private let scroll = NSScrollView(frame: NSRect(x: 20, y: 15, width: 320, height: 98))
    private var controls = [Control: NSView]()
    private let text = NSTextView(frame: NSRect(x: 0, y: 0, width: 280, height: 1000))
    private var values: [Control: String] = [.first: "abc"]
    private var original = [Control: String]()
    private var sample: FixturePoint?
    private var editor: NSTextView? { main.firstResponder as? NSTextView }
    private var monitor: Any?
    private var trial: Trial?
    private var tag: Int64 = 0
    private var seen = Observation()
    private var origin: CGFloat = 0
    private var watching = false
    private var starting = true
    private var startupChanges = 0
    private var yielded = false

    private func reply(_ message: Reply) {
        do { try send(message, to: .standardOutput) } catch { exit(1) }
    }

    private func stop(_ reason: String) -> Never {
        reply(.stopped(reason))
        exit(1)
    }

    func run(swift: Bool) {
        NSApp.delegate = self
        let area = NSScreen.screens[0].visibleFrame
        for w in [other, main] {
            w.delegate = self
            w.setFrameOrigin(NSPoint(x: area.midX + 8, y: area.midY + (w === main ? -98 : -224)))
        }
        main.setAccessibilityIdentifier(Control.first.windowID)
        other.setAccessibilityIdentifier(Control.other.windowID)
        for (id, y) in [(Control.first, 246), (.second, 202), (.other, 26)] {
            let view: NSView
            if swift {
                let value = Binding<String>(get: { [weak self] in self?.values[id] ?? "" },
                                            set: { [weak self] in self?.values[id] = $0 })
                view = NSHostingView(rootView: SwiftField(control: id, value: value) { [weak self] in
                    self?.seen.action = id
                })
            } else {
                let field = NSTextField()
                field.placeholderString = id.rawValue
                field.stringValue = values[id] ?? ""
                field.target = self
                field.action = #selector(submit(_:))
                field.setAccessibilityIdentifier(id.identifier)
                view = field
            }
            view.frame = NSRect(x: 20, y: y, width: 320, height: 32)
            controls[id] = view
            (id == .other ? other : main).contentView?.addSubview(view)
        }
        let button = NSButton(title: "Press", target: self, action: #selector(pressed(_:)))
        let checkbox = NSButton(checkboxWithTitle: "Check", target: self, action: #selector(pressed(_:)))
        let popup = NSPopUpButton(frame: .zero, pullsDown: false)
        popup.addItems(withTitles: ["One", "Two"])
        popup.menu?.delegate = self
        for (id, view, x) in [(Control.normal, button, 12), (.checkbox, checkbox, 126), (.popup, popup, 238)] {
            view.frame = NSRect(x: x, y: 137, width: 108, height: 36)
            view.setAccessibilityIdentifier(id.identifier)
            main.contentView?.addSubview(view)
            controls[id] = view
        }
        // Use an AppKit text view for both groups so points come from the
        // actual glyphs. The first, second and other fields vary by toolkit.
        text.isRichText = false
        text.allowsUndo = true
        text.font = .monospacedSystemFont(ofSize: 14, weight: .regular)
        text.minSize = NSSize(width: 0, height: 1000)
        text.isVerticallyResizable = true
        text.autoresizingMask = [.width]
        text.textContainer?.widthTracksTextView = true
        text.string = Trial.sample
        text.setAccessibilityIdentifier(Control.text.identifier)
        scroll.scrollerStyle = .legacy
        scroll.hasVerticalScroller = true
        scroll.documentView = text
        main.contentView?.addSubview(scroll)
        controls[.text] = text
        guard let bar = scroll.verticalScroller else { stop("Missing scroll bar") }
        bar.setAccessibilityIdentifier(Control.scroll.identifier)
        controls[.scroll] = bar
        let menu = NSMenu()
        menu.addItem(withTitle: "Fixture", action: nil, keyEquivalent: "").submenu = NSMenu()
        let edit = menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        edit.submenu = NSMenu(title: "Edit")
        edit.submenu?.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = menu
        other.orderFrontRegardless()
        main.orderFrontRegardless()
        main.contentView?.layoutSubtreeIfNeeded()
        scroll.contentView.scroll(to: .zero)
        scroll.reflectScrolledClipView(scroll.contentView)
        // Seed a local responder, without activating B or clicking in it.
        if !swift { main.makeFirstResponder(controls[.first]) }
        monitor = NSEvent.addLocalMonitorForEvents(matching: monitoredEvents) { [weak self] event in
            MainActor.assumeIsolated { self?.observe(event) }
            return event
        }
        watching = true
        receive(Command.self, from: .standardInput) { [weak self] message in
            guard let message else { exit(0) }
            self?.handle(message)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [self] in
            reply(.ready(UInt32(main.windowNumber), UInt32(other.windowNumber)))
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { exit(1) }
        NSApp.run()
    }

    private func checkFocus() {
        if NSApp.isActive || main.isKeyWindow || other.isKeyWindow { stop("B gained focus") }
        if !main.isVisible || !other.isVisible { stop("B window unavailable") }
    }

    private func gainedFocus(key: String? = nil, active: Bool = false) {
        guard watching else { return }
        if starting {
            startupChanges += 1
            return
        }
        guard trial != nil else { stop("B gained focus outside a trial") }
        reply(.focus(tag, key, active, ProcessInfo.processInfo.systemUptime))
    }
    func windowDidBecomeKey(_ notification: Notification) {
        gainedFocus(key: notification.object as? NSWindow === main ? "main" : "second")
    }
    func applicationDidBecomeActive(_ notification: Notification) { gainedFocus(active: true) }
    func windowWillClose(_ notification: Notification) { stop("B closed") }
    func windowWillMove(_ notification: Notification) { if watching { stop("B moved") } }

    private func responder(_ w: NSWindow) -> String {
        guard let view = w.firstResponder as? NSView else { return "-" }
        for id in [Control.first, .second, .other, .text] {
            guard let field = controls[id], field.window === w else { continue }
            if view === field || view.isDescendant(of: field) { return id.rawValue }
            if let text = view as? NSTextView, let owner = text.delegate as? NSView,
               owner === field || owner.isDescendant(of: field) { return id.rawValue }
        }
        return "otherView"
    }

    private var responders: String { responder(main) + "/" + responder(other) }

    private func handle(_ command: Command) {
        switch command {
        case .sampleStartup:
            guard starting, main.isVisible, other.isVisible else { stop("B unavailable during setup") }
            // Yield only to our own controller. A independently checks the
            // foreground PID and both window owners before accepting.
            let parent = NSRunningApplication(processIdentifier: getppid())
            let matches = FixtureFocus.sameExecutable(parent?.executableURL, Bundle.main.executableURL)
            if !yielded, NSApp.isActive, let parent, matches,
               NSWorkspace.shared.frontmostApplication?.processIdentifier == getpid() {
                NSApp.yieldActivation(to: parent)
                yielded = true
            }
            let key = main.isKeyWindow ? "main" : (other.isKeyWindow ? "second" : nil)
            reply(.startup(FixtureFocus(active: NSApp.isActive, key: key,
                                        changes: startupChanges, yielded: yielded, parentMatches: matches)))
        case let .arm(step, token):
            starting = false
            checkFocus()
            guard trial == nil, token > 0, let view = controls[step.control], let window = view.window
            else { stop("B could not arm") }
            trial = step
            tag = token
            seen = Observation()
            seen.before = responders
            if step.control == .first, let editor, editor.string == "abc" {
                editor.setSelectedRange(step == .replace ? NSRange(location: 1, length: 1) : NSRange(location: 3, length: 0))
            }
            if let edit = step.edit {
                text.string = edit.original
                text.setSelectedRange(edit.initial)
            } else {
                text.setSelectedRange(NSRange(location: Trial.sample.utf16.count, length: 0))
            }
            text.undoManager?.removeAllActions()
            scroll.contentView.scroll(to: NSPoint(x: 0, y: step.control == .scroll ? 400 : 0))
            scroll.reflectScrolledClipView(scroll.contentView)
            origin = scroll.contentView.bounds.minY
            original = contents()
            let center = view.convert(NSPoint(x: view.bounds.midX, y: view.bounds.midY), to: nil)
            var position = FixturePoint(point: screenPoint(window.convertPoint(toScreen: center)))
            if step.control == .text {
                switch step {
                case .below: position.point = glyph(0, below: true)
                case .afterLast: position.point = glyph(Trial.sample.utf16.count)
                case .twoWords:
                    position.point = glyph(0)
                    position.end = glyph(10)
                default: position.point = glyph(step.edit == nil ? 8 : 0)
                }
            } else if step.control == .scroll {
                position.scrollSpan = text.bounds.height - scroll.contentView.bounds.height
                position.scrollOrigin = origin
            }
            sample = position
            reply(.armed(tag, position))
        case let .measure(token):
            guard let step = trial, token == tag else { stop("B measurement out of sequence") }
            if NSApp.isActive || main.isKeyWindow || other.isKeyWindow {
                let key = main.isKeyWindow ? "main" : (other.isKeyWindow ? "second" : nil)
                gainedFocus(key: key, active: NSApp.isActive)
            }
            seen.after = responders
            let final = contents()
            seen.changed = [.first, .second, .other, .text].filter {
                !(final[$0] ?? "").utf16.elementsEqual((original[$0] ?? "").utf16)
            }
            if let expected = step.expected, let value = final[step.control] {
                seen.exact = value.utf16.elementsEqual(expected.utf16)
            }
            if step.control == .text {
                seen.selection = text.selectedRange()
                if step == .unicodeUndo {
                    let canUndo = text.undoManager?.canUndo == true
                    if canUndo { text.undoManager?.undo() }
                    seen.undo = canUndo && seen.exact && text.string == Trial.sample
                }
            } else if step.control == .scroll, let goal = sample?.scrollGoal(step) {
                seen.offset = scroll.contentView.bounds.minY - origin
                seen.reached = abs(scroll.contentView.bounds.minY - goal) <= 1
            } else if step.control == .first {
                seen.selection = editor?.selectedRange()
            }
            reply(.measured(tag, seen))
            trial = nil
        }
    }

    private func screenPoint(_ p: CGPoint) -> CGPoint {
        CGPoint(x: p.x, y: NSScreen.screens[0].frame.maxY - p.y)
    }

    private func glyph(_ index: Int, below: Bool = false) -> CGPoint {
        let end = index == text.string.utf16.count
        let rect = text.firstRect(forCharacterRange: NSRange(location: index, length: end ? 0 : 1), actualRange: nil)
        let point = screenPoint(CGPoint(x: rect.midX, y: rect.midY))
        return CGPoint(x: point.x + (end ? 3 : 0), y: point.y + (below ? 42 : 0))
    }

    private func contents() -> [Control: String] {
        var all: [Control: String] = [.text: text.string]
        for id in [Control.first, .second, .other] {
            if let field = controls[id] as? NSTextField {
                all[id] = field.currentEditor()?.string ?? field.stringValue
            } else {
                all[id] = values[id] ?? ""
            }
        }
        return all
    }

    private func observe(_ event: NSEvent) {
        guard event.type == .keyDown || event.type == .keyUp, let code = trial?.keyCode, event.keyCode == code,
              event.cgEvent?.getIntegerValueField(.eventSourceUserData) == tag
        else { stop("Manual or unexpected input in B") }
        if event.type == .keyDown { seen.key = true }
    }

    @objc private func submit(_ sender: NSTextField) {
        seen.action = controls.first { $0.value === sender }?.key
    }

    @objc private func pressed(_ sender: NSButton) {
        if sender === controls[.normal] { seen.action = .normal }
        if sender === controls[.checkbox], sender.state == .on { seen.action = .checkbox }
    }

    func menuWillOpen(_ menu: NSMenu) {
        guard trial == .menu, menu === (controls[.popup] as? NSPopUpButton)?.menu else {
            stop("Unexpected menu")
        }
        seen.menuOpened = true
        RunLoop.main.perform(inModes: [.eventTracking, .default]) { [weak self] in
            MainActor.assumeIsolated {
                (self?.controls[.popup] as? NSPopUpButton)?.menu?.cancelTracking()
            }
        }
    }

    func menuDidClose(_ menu: NSMenu) { seen.menuClosed = true }
}
