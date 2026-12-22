import AppKit

@MainActor private final class Child {
    let process = Process()
    let input = Pipe(), output = Pipe()
    var windows = [UInt32]()
    init(toolkit: String) throws {
        process.executableURL = Bundle.main.executableURL
        process.arguments = ["--fixture", toolkit]
        process.standardInput = input
        process.standardOutput = output
        try process.run()
    }

    func close() {
        try? input.fileHandleForWriting.close()
        if process.isRunning { process.terminate() }
    }

    // Only our live subprocess, with both announced windows still on screen.
    func verifyWindows() throws -> [UInt32: CGRect] {
        guard process.isRunning, windows.count == 2, !windows.contains(0), windows[0] != windows[1]
        else { throw ProbeFailure.stopped("B unavailable") }
        let pid = process.processIdentifier
        var boundsByID = [UInt32: CGRect]()
        for id in windows {
            guard let rows = CGWindowListCopyWindowInfo(.optionIncludingWindow, id) as? [[String: Any]],
                  let row = rows.first, row[kCGWindowOwnerPID as String] as? pid_t == pid,
                  row[kCGWindowNumber as String] as? UInt32 == id,
                  row[kCGWindowIsOnscreen as String] as? Bool == true,
                  let bounds = row[kCGWindowBounds as String] as? NSDictionary,
                  let rect = CGRect(dictionaryRepresentation: bounds) else { throw ProbeFailure.stopped("B window changed") }
            boundsByID[id] = rect
        }
        return boundsByID
    }

    func verify(_ trial: Trial, at point: CGPoint) throws -> (pid_t, UInt32) {
        let bounds = try verifyWindows()
        let target = windows[trial.control == .other ? 1 : 0]
        guard bounds[target]?.contains(point) == true else { throw ProbeFailure.stopped("B window changed") }
        return (process.processIdentifier, target)
    }

    func post(_ trial: Trial, point: CGPoint, local: CGPoint, tag: Int64) throws -> String {
        let (pid, target) = try verify(trial, at: point)
        var events = [CGEvent?]()
        if trial.key {
            for down in [true, false] {
                let event = CGEvent(keyboardEventSource: nil, virtualKey: 12, keyDown: down)
                event?.keyboardSetUnicodeString(stringLength: 1, unicodeString: [0x71])
                events.append(event)
            }
        } else if trial.click {
            for type in [CGEventType.leftMouseDown, .leftMouseUp] {
                let event: CGEvent?
                if trial.windowEvent {
                    let down = type == .leftMouseDown
                    let mouse = NSEvent.mouseEvent(with: down ? .leftMouseDown : .leftMouseUp,
                        location: local, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                        windowNumber: Int(target), context: nil, eventNumber: 1,
                        clickCount: 1, pressure: down ? 1 : 0)
                    // Prepare both events before posting either half of the click.
                    guard let copy = mouse?.cgEvent?.copy() else { return "NSEvent gave no CGEvent" }
                    copy.location = point
                    event = copy
                } else {
                    event = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point,
                                    mouseButton: .left)
                }
                event?.setIntegerValueField(.mouseEventClickState, value: 1)
                events.append(event)
            }
        } else if trial.control == .scroll {
            let event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                                wheel1: -72, wheel2: 0, wheel3: 0)
            event?.location = point
            events.append(event)
        }
        guard !events.isEmpty, !events.contains(where: { $0 == nil }), process.isRunning else {
            throw ProbeFailure.stopped("Event preparation failed")
        }
        for event in events.compactMap({ $0 }) {
            if trial.withID {
                event.setIntegerValueField(.mouseEventWindowUnderMousePointer, value: Int64(target))
                event.setIntegerValueField(.mouseEventWindowUnderMousePointerThatCanHandleThisEvent,
                                           value: Int64(target))
            }
            event.flags = []
            event.setIntegerValueField(.eventSourceUserData, value: tag)
            event.postToPid(pid)
        }
        return ""
    }

    private func attribute(_ hit: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(hit, name as CFString, &value) == .success else { return nil }
        return value
    }

    func lookup(_ trial: Trial, at point: CGPoint) throws -> AXUIElement? {
        let (pid, _) = try verify(trial, at: point)
        let app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, 0.1)
        var element: AXUIElement?
        let lookup = AXUIElementCopyElementAtPosition(app, Float(point.x), Float(point.y), &element)
        guard lookup == .success, let hit = element else { return nil }
        var owner: pid_t = 0
        guard AXUIElementGetPid(hit, &owner) == .success, owner == pid, process.isRunning
        else { throw ProbeFailure.stopped("AX target changed") }
        AXUIElementSetMessagingTimeout(hit, 0.1)
        guard attribute(hit, kAXIdentifierAttribute) as? String == trial.control.identifier,
              attribute(hit, kAXRoleAttribute) as? String == (trial.focus ? kAXTextFieldRole : kAXButtonRole)
        else { return nil }
        return hit
    }

    func accessibility(_ trial: Trial, hit: AXUIElement, at point: CGPoint) throws -> (String, Bool) {
        _ = try verify(trial, at: point)
        AXUIElementSetMessagingTimeout(hit, 0.5)
        if trial == .press {
            let status = AXUIElementPerformAction(hit, kAXPressAction as CFString)
            return ("AXPress=\(status.rawValue)", status == .success)
        }
        let focused = kAXFocusedAttribute as CFString
        var settable = DarwinBoolean(false)
        let query = AXUIElementIsAttributeSettable(hit, focused, &settable)
        let before = attribute(hit, kAXFocusedAttribute) as? Bool
        guard query == .success, settable.boolValue else {
            return ("AXFocused settable=false query=\(query.rawValue)", false)
        }
        let result = AXUIElementSetAttributeValue(hit, focused, kCFBooleanTrue)
        let after = attribute(hit, kAXFocusedAttribute) as? Bool
        let readback = [before, after].map { $0.map(String.init) ?? "?" }.joined(separator: "→")
        return ("AXFocused settable=true status=\(result.rawValue) readback=\(readback)",
                result == .success && after == true)
    }
}

@MainActor final class Controller: NSObject, NSWindowDelegate, NSApplicationDelegate {
    private let window = testWindow("Qoo Input Probe — A", 400, 420)
    private let field = NSTextField()
    private let status = NSTextField(wrappingLabelWithString: "")
    private let start = NSButton(title: "Start", target: nil, action: nil)
    private let setup = NSButton(title: "Check Setup", target: nil, action: nil)
    private let summary = NSTextView()
    private var child: Child?
    private var monitor: Any?
    private var running = false
    private var lines = [String]()
    private var groups = [(String, [Trial])]()
    private var setupOnly = false
    private var startup: Startup?
    private var groupIndex = 0
    private var generation = 0
    private var sequence = SequenceGuard([])
    private var focus: FocusEvidence?
    private var partial: Observation?
    private var lostA = false
    private var recovering = false
    private var ax = ("", false)

    func run() {
        NSApp.delegate = self
        window.delegate = self
        let area = NSScreen.screens[0].visibleFrame
        window.setFrameOrigin(NSPoint(x: area.midX - 408, y: area.midY - 220))
        status.frame = NSRect(x: 16, y: 350, width: 363, height: 58)
        start.frame = NSRect(x: 12, y: 304, width: 93, height: 36)
        start.target = self
        start.action = #selector(begin(_:))
        setup.frame = NSRect(x: 106, y: 304, width: 122, height: 36)
        setup.target = self
        setup.action = #selector(begin(_:))
        field.frame = NSRect(x: 236, y: 307, width: 146, height: 27)
        field.placeholderString = "Do not type."
        let scroll = NSScrollView(frame: NSRect(x: 16, y: 16, width: 368, height: 276))
        scroll.hasVerticalScroller = true
        summary.isEditable = false
        summary.isSelectable = true
        summary.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        summary.frame.size = scroll.contentSize
        summary.isVerticallyResizable = true
        summary.textContainer?.widthTracksTextView = true
        scroll.documentView = summary
        for view in [status, start, setup, field, scroll] { window.contentView?.addSubview(view) }
        let menu = NSMenu()
        let app = menu.addItem(withTitle: "Probe", action: nil, keyEquivalent: "")
        app.submenu = NSMenu()
        app.submenu?.addItem(withTitle: "Quit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        edit.submenu = NSMenu(title: "Edit")
        edit.submenu?.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.submenu?.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = menu
        status.stringValue = "Use a disposable desktop. After either choice leave the mouse and keyboard alone until the summary appears."
        summary.string = "Check Setup opens the test windows without sending input or requiring permissions.\n\nStart runs the full AppKit and SwiftUI tests. B receives keys, mouse and scroll events, AXPress and AXFocused. Press Escape in A to interrupt."
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
        NSApp.run()
    }

    @objc private func begin(_ sender: NSButton) {
        guard !running else { return }
        setupOnly = sender === setup
        guard setupOnly || AXIsProcessTrusted() else {
            status.stringValue = "Allow Qoo Input Probe in Privacy & Security → Accessibility. Quit and reopen if needed."
            return
        }
        guard NSScreen.screens[0].visibleFrame.width >= 836, NSScreen.screens[0].visibleFrame.height >= 480 else {
            status.stringValue = "This test needs a desktop at least 836 × 480 points."
            return
        }
        start.isEnabled = false
        setup.isEnabled = false
        groups = ["appkit", "swiftui"].flatMap { toolkit in
            (setupOnly ? [[Trial.key]] : Trial.groups).map { (toolkit, $0) }
        }
        startup = nil
        field.stringValue = ""
        window.makeFirstResponder(field)
        running = true
        groupIndex = 0
        generation += 1
        sequence = SequenceGuard([])
        recovering = false
        ax = ("", false)
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        lines = ["Qoo Input Probe build \(build) — macOS \(ProcessInfo.processInfo.operatingSystemVersionString)",
                 "responder=main/second window, down/up=local observations, -=unseen"]
        if setupOnly { lines.append("Setup only — no input") }
        summary.string = "Hands off until finished. Closing A ends the test."
        countdown(3)
    }

    private func countdown(_ seconds: Int) {
        guard checkFocus() else { return }
        if seconds > 0 {
            status.stringValue = "Let go now. Starting in \(seconds)…"
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self, generation] in
                guard let self, self.generation == generation else { return }
                self.countdown(seconds - 1)
            }
            return
        }
        monitor = NSEvent.addLocalMonitorForEvents(matching: monitoredEvents) { [weak self] event in
            MainActor.assumeIsolated {
                guard let self else { return }
                let tag = event.cgEvent?.getIntegerValueField(.eventSourceUserData)
                self.finish(tag == self.sequence.tag ? "Test event went to A" : "Manual or unexpected input in A")
            }
            return nil
        }
        launch()
    }

    private func launch() {
        guard checkFocus() else { return }
        guard groupIndex < groups.count else { finish(nil); return }
        let (toolkit, steps) = groups[groupIndex]
        if steps.first == .key { lines.append(toolkit == "appkit" ? "AppKit" : "SwiftUI") }
        status.stringValue = "Starting \(toolkit)…"
        sequence = SequenceGuard(steps, setupOnly: setupOnly)
        startup = Startup()
        lostA = false
        ax = ("", false)
        do {
            let next = try Child(toolkit: toolkit)
            child = next
            receive(Reply.self, from: next.output.fileHandleForReading) { [weak self, weak next] reply in
                guard let self, let next, self.child === next else { return }
                guard let reply else { self.finish("B disconnected"); return }
                do { try self.handle(reply, from: next) }
                catch ProbeFailure.stopped(let reason) { self.finish(reason) }
                catch { self.finish("B communication failed") }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self, weak next] in
                guard let self, let next, self.child === next, next.windows.isEmpty else { return }
                self.finish("B did not become ready")
            }
        } catch { finish("Could not start B") }
    }

    private func checkFocus() -> Bool {
        guard running else { return false }
        let foreground = front(child)
        guard window.isKeyWindow, NSApp.isActive, field.currentEditor() != nil, field.stringValue.isEmpty,
              foreground == .a else {
            finish("A is no longer frontmost, key and editing an empty field" + foreground.stopDetail)
            return false
        }
        guard setupOnly || AXIsProcessTrusted() else { finish("Accessibility access lost"); return false }
        return true
    }

    private func front(_ child: Child?) -> Startup.Front {
        guard let app = NSWorkspace.shared.frontmostApplication else { return .unknown }
        if app.processIdentifier == getpid() { return .a }
        if let child, child.process.isRunning && app.processIdentifier == child.process.processIdentifier { return .b }
        return .other(app.bundleIdentifier)
    }

    private func settle(_ child: Child, state: FixtureFocus) throws {
        guard startup != nil, child.windows.count == 2 else { throw ProbeFailure.stopped("Unexpected setup sample") }
        _ = try child.verifyWindows()
        guard field.stringValue.isEmpty else { throw ProbeFailure.stopped("A field changed during setup") }
        let decision = try startup?.sample(front: front(child), active: NSApp.isActive,
            key: window.isKeyWindow, editing: field.currentEditor() != nil,
            b: state, at: ProcessInfo.processInfo.systemUptime)
        switch decision {
        case .activateA:
            if front(child) == .b { NSApp.activate() }
        case .restoreEditor:
            if !window.isKeyWindow { window.makeKey() }
            if field.currentEditor() == nil { window.makeFirstResponder(field) }
        case .ready:
            guard checkFocus(), let settled = startup else { return }
            if setupOnly || settled.losses > 0 || state.changes > 0 || state.yielded || !state.parentMatches {
                lines.append("Setup group \(groupIndex + 1) settled — " + settled.detail)
            }
            startup = nil
            try sequence.begin()
            try arm(child)
            return
        case .wait, nil: break
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self, weak child] in
            guard let self, let child, self.child === child, self.startup != nil else { return }
            do { try send(Command.sampleStartup, to: child.input.fileHandleForWriting) }
            catch { self.finish("B closed during setup") }
        }
    }

    private func arm(_ child: Child) throws {
        guard checkFocus() else { return }
        guard let step = sequence.step else { throw ProbeFailure.stopped("Unexpected trial") }
        let tag = sequence.tag
        ax = ("", false)
        focus = nil
        partial = nil
        lostA = false
        let name = setupOnly ? "check setup" : step.rawValue
        status.stringValue = "Hands off — \(name)  group \(groupIndex + 1)/\(groups.count)"
        try send(Command.arm(step, tag), to: child.input.fileHandleForWriting)
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self, weak child, tag] in
            guard let self, let child, self.child === child, self.sequence.tag == tag else { return }
            guard step.click, self.sequence.inFlight else { self.finish("B timed out"); return }
            let report = (self.partial ?? Observation()).line(step, ax: "", succeeded: false)
            self.lines.append(report + "  timed out" + (self.focus?.summary ?? ""))
            self.advance(child)
        }
    }

    private func prepareAccessibility(_ step: Trial, child: Child, point: CGPoint, token: Int64) async {
        do {
            let result = try await findControl { () throws -> AXUIElement? in
                guard self.child === child, sequence.tag == token, checkFocus() else { throw CancellationError() }
                return try child.lookup(step, at: point)
            }
            guard self.child === child, sequence.tag == token, checkFocus() else { return }
            _ = try sequence.dispatch(token)
            let prefix = "AX tries=\(result.tries) "
            if let hit = result.hit {
                focus = FocusEvidence(sent: ProcessInfo.processInfo.systemUptime)
                let (detail, success) = try child.accessibility(step, hit: hit, at: point)
                ax = (prefix + detail, success)
            } else {
                ax = (prefix + "AX control not verified, no action", false)
            }
            measure(child, token: token)
        } catch is CancellationError { return }
        catch ProbeFailure.stopped(let reason) { finish(reason) }
        catch { finish("AX preparation failed") }
    }

    private func measure(_ child: Child, token: Int64) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self, weak child] in
            guard let self, let child, self.child === child, self.sequence.tag == token else { return }
            do {
                try self.sequence.measure(token)
                try send(Command.measure(token), to: child.input.fileHandleForWriting)
            } catch { self.finish("B closed during the trial") }
        }
    }

    private func handle(_ reply: Reply, from child: Child) throws {
        switch reply {
        case let .ready(main, other) where child.windows.isEmpty:
            child.windows = [main, other]
            try send(Command.sampleStartup, to: child.input.fileHandleForWriting)
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self, weak child] in
                guard let self, let child, self.child === child, self.startup != nil else { return }
                self.finish("Focus did not settle within three seconds")
            }
        case let .startup(state):
            try settle(child, state: state)
        case let .armed(token, point, local):
            guard checkFocus() else { return }
            let step = try sequence.prepare(token)
            if sequence.setupOnly {
                _ = try child.verify(step, at: point)
                lines.append("Ready for key — no input sent")
                advance(child)
                return
            }
            if step.focus || step == .press {
                Task { [weak self] in
                    await self?.prepareAccessibility(step, child: child, point: point, token: token)
                }
            } else {
                _ = try sequence.dispatch(token)
                focus = FocusEvidence(sent: ProcessInfo.processInfo.systemUptime)
                let issue = try child.post(step, point: point, local: local, tag: token)
                if !issue.isEmpty {
                    focus = nil
                    ax = (issue, false)
                }
                measure(child, token: token)
            }
        case let .focus(token, key, active, time) where sequence.inFlight && sequence.tag == token:
            guard focus != nil else { throw ProbeFailure.stopped("B gained focus without dispatch") }
            try focus?.record(window: key, activated: active, at: time)
        case let .tracking(token, observation) where sequence.inFlight && sequence.tag == token:
            partial = observation
        case let .measured(token, observation):
            let step = try sequence.complete(token)
            lines.append(observation.line(step, ax: ax.0, succeeded: ax.1) + (focus?.summary ?? ""))
            if let paired = sequence.step {
                if focus?.tookFocus != true && !lostA { try arm(child); return }
                lines.append("\(paired.rawValue) skipped — background focus changed")
            }
            advance(child)
        case .stopped(let reason): finish(reason)
        default: finish("Unexpected reply from B")
        }
    }

    private func lostFocus() {
        guard running, !recovering else { return }
        if startup != nil {
            startup?.lostFocus()
            if let child {
                let foreground = front(child)
                if case .other = foreground { finish("Another app became frontmost during setup" + foreground.stopDetail) }
            }
            return
        }
        guard sequence.inFlight else {
            let foreground = front(child)
            finish("A lost focus before dispatch, front=\(foreground.label) key=\(window.isKeyWindow) active=\(NSApp.isActive)"
                + foreground.stopDetail)
            return
        }
        lostA = true
    }

    private func advance(_ previous: Child) {
        let foreground = front(previous)
        let childInFront = foreground == .b
        guard foreground == .a || childInFront,
              !lostA || focus?.tookFocus == true || childInFront else {
            finish("Unexpected loss of focus in A" + foreground.stopDetail)
            return
        }
        if childInFront && focus?.tookFocus != true { lines.append("B frontmost at end of trial") }
        recovering = true
        child = nil
        if childInFront { NSApp.activate() }
        previous.close()
        recover(previous, deadline: .now() + 2)
    }

    private func recover(_ previous: Child, deadline: DispatchTime) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self, generation] in
            guard let self, self.running, self.generation == generation, self.recovering else { return }
            let foreground = self.front(previous)
            if foreground.canRecover(active: NSApp.isActive, childRunning: previous.process.isRunning) {
                if !self.window.isKeyWindow { self.window.makeKey() }
                if self.field.currentEditor() == nil { self.window.makeFirstResponder(self.field) }
                if self.window.isKeyWindow && self.field.currentEditor() != nil {
                    self.recovering = false
                    self.groupIndex += 1
                    self.launch()
                    return
                }
            }
            if DispatchTime.now() >= deadline { self.finish("A did not recover within two seconds" + foreground.stopDetail) }
            else { self.recover(previous, deadline: deadline) }
        }
    }

    private func finish(_ reason: String?) {
        guard running else { return }
        running = false
        if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil }
        child?.close()
        child = nil
        if let reason {
            let step = startup == nil ? sequence.step?.rawValue ?? "setup" : "setup"
            if let startup { lines.append("Setup group \(groupIndex + 1) — " + startup.detail) }
            if !ax.0.isEmpty { lines.append(ax.0) }
            lines.append("Stopped at \(step) — \(reason). Remaining trials skipped.")
        } else if setupOnly { lines.append("Setup finished. No input trials ran.") }
        else { lines.append("Finished. Focus changes are reported per trial.") }
        status.stringValue = "Summary selected. Press ⌘C to copy it."
        start.isEnabled = true
        setup.isEnabled = true
        summary.string = lines.joined(separator: "\n")
        window.makeFirstResponder(summary)
        summary.selectAll(nil)
    }

    func windowDidResignKey(_ notification: Notification) { lostFocus() }
    func applicationDidResignActive(_ notification: Notification) { lostFocus() }
    func windowWillMove(_ notification: Notification) { finish("A moved") }
    func applicationWillTerminate(_ notification: Notification) { child?.close() }
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
}
