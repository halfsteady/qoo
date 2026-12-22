import AppKit
import SwiftUI

@MainActor private final class TestButton: NSButton {
    var allowFirst = false
    var observed: (() -> Void)?
    var asked: (() -> Void)?
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        asked?()
        return allowFirst
    }
    override func mouseDown(with event: NSEvent) {
        observed?()
        super.mouseDown(with: event)
    }
}

private struct SwiftField: View {
    let control: Control
    @Binding var value: String
    @FocusState private var editing: Bool
    var body: some View {
        TextField(control.rawValue, text: $value)
            .textFieldStyle(.roundedBorder)
            .accessibilityIdentifier(control.identifier)
            .focused($editing)
            .onAppear { if control == .first { editing = true } }
    }
}

@MainActor final class Target: NSObject, NSWindowDelegate, NSApplicationDelegate, NSTextFieldDelegate {
    private let main = testWindow("B — controls", 360, 300)
    private let other = testWindow("B — second window", 360, 88)
    private let scroll = NSScrollView(frame: NSRect(x: 20, y: 15, width: 320, height: 98))
    private var controls = [Control: NSView]()
    private var values = [Control: String]()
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
        for (id, y) in [(Control.first, 246), (.second, 202), (.other, 26)] {
            let view: NSView
            if swift {
                let value = Binding<String>(get: { [weak self] in self?.values[id] ?? "" },
                                            set: { [weak self] in self?.changed(id, $0) })
                view = NSHostingView(rootView: SwiftField(control: id, value: value))
            } else {
                let field = NSTextField()
                field.placeholderString = id.rawValue
                field.delegate = self
                field.setAccessibilityIdentifier(id.identifier)
                view = field
            }
            view.frame = NSRect(x: 20, y: y, width: 320, height: 32)
            controls[id] = view
            (id == .other ? other : main).contentView?.addSubview(view)
        }
        for (id, x) in [(Control.normal, 20), (.accepts, 190)] {
            let button = TestButton(frame: NSRect(x: x, y: 137, width: 150, height: 42))
            button.bezelStyle = .rounded
            button.title = "Test button"
            button.target = self
            button.action = #selector(pressed(_:))
            button.setAccessibilityIdentifier(id.identifier)
            button.allowFirst = id == .accepts
            button.asked = { [weak self] in self?.seen.firstMouseAsked = true }
            button.observed = { [weak self] in
                guard let self, self.trial?.click == true else { return }
                self.seen.mouseDown = id
                // The button may enter a tracking loop and never see up.
                self.reply(.tracking(self.tag, self.seen))
            }
            main.contentView?.addSubview(button)
            controls[id] = button
        }
        let document = NSView(frame: NSRect(x: 0, y: 0, width: 280, height: 1000))
        for i in 0..<30 {
            let label = NSTextField(labelWithString: "Scroll test    \(i)")
            label.frame = NSRect(x: 14, y: 30 * i, width: 220, height: 22)
            document.addSubview(label)
        }
        scroll.documentView = document
        scroll.hasVerticalScroller = true
        main.contentView?.addSubview(scroll)
        controls[.scroll] = scroll
        other.orderFrontRegardless()
        main.orderFrontRegardless()
        main.contentView?.layoutSubtreeIfNeeded()
        scroll.contentView.scroll(to: NSPoint(x: 0, y: 400))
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
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [self] in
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
        for id in [Control.first, .second, .other] {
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
            origin = scroll.contentView.bounds.minY
            let center = view.convert(NSPoint(x: view.bounds.midX, y: view.bounds.midY), to: nil)
            let location = window.convertPoint(toScreen: center)
            let point = CGPoint(x: location.x, y: NSScreen.screens[0].frame.maxY - location.y)
            reply(.armed(tag, point, center))
        case let .measure(token):
            guard trial != nil, token == tag else { stop("B measurement out of sequence") }
            if NSApp.isActive || main.isKeyWindow || other.isKeyWindow {
                let key = main.isKeyWindow ? "main" : (other.isKeyWindow ? "second" : nil)
                gainedFocus(key: key, active: NSApp.isActive)
            }
            seen.after = responders
            seen.offset = Double(scroll.contentView.bounds.minY - origin)
            reply(.measured(tag, seen))
            trial = nil
        }
    }

    private func observe(_ event: NSEvent) {
        guard let trial, event.cgEvent?.getIntegerValueField(.eventSourceUserData) == tag
        else { stop("Manual or unexpected input in B") }
        switch event.type {
        case .keyDown where trial.key: seen.key = true
        case .keyUp where trial.key: break
        case .scrollWheel where trial.control == .scroll: seen.scroll = true
        case .leftMouseDown, .leftMouseUp:
            guard trial.click, let button = controls[trial.control],
                  let window = button.window, let root = window.contentView else { stop("Unexpected click") }
            let own = event.windowNumber == window.windowNumber
            let at = event.locationInWindow
            let inside = own && button.bounds.contains(button.convert(at, from: nil))
            let hit = own ? root.hitTest(root.superview?.convert(at, from: nil) ?? at) : nil
            let matches = hit === button || hit?.isDescendant(of: button) == true
            let destination = event.window == nil ? "none" : (own ? "target" : "different")
            let line = "[window=\(destination),number=\(event.windowNumber),inside=\(inside),hit=\(matches)]"
            if event.type == .leftMouseDown { seen.down = line } else { seen.up = line }
            reply(.tracking(tag, seen))
        default: stop("Unexpected event in B")
        }
    }

    @objc private func pressed(_ sender: NSButton) {
        guard let trial, trial.click || trial == .press else { stop("Unexpected button action") }
        seen.action = sender === controls[.normal] ? .normal : .accepts
    }

    func controlTextDidChange(_ notification: Notification) {
        guard let field = notification.object as? NSTextField,
              let id = controls.first(where: { $0.value === field })?.key else { return }
        changed(id, field.stringValue)
    }

    private func changed(_ id: Control, _ text: String) {
        let previous = values[id] ?? ""
        if text == previous { return }
        guard trial?.key == true, text == previous + "q", seen.changed == nil else { stop("Unexpected field edit") }
        values[id] = text
        seen.changed = id
    }
}
