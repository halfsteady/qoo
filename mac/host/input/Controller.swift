import AppKit

@MainActor final class Child {
    let process = Process()
    let input = Pipe(), output = Pipe()
    var windows = [UInt32]()
    var menuStatus: Int32?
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

    func post(_ trial: Trial, point: CGPoint, tag: Int64) throws {
        guard let code = trial.keyCode,
              let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true),
              let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false)
        else { throw ProbeFailure.stopped("Event preparation failed") }
        for event in [down, up] {
            if trial == .keyMain || trial == .keyRaised {
                event.keyboardSetUnicodeString(stringLength: 1, unicodeString: [0x71])
            }
            event.flags = trial == .selectAll ? .maskCommand : []
            event.setIntegerValueField(.eventSourceUserData, value: tag)
        }
        let (pid, _) = try verify(trial, at: point)
        down.postToPid(pid)
        up.postToPid(pid)
    }
}

@MainActor final class Controller: NSObject, NSWindowDelegate, NSApplicationDelegate {
    private let window = testWindow("Qoo Input Probe — A", 400, 420)
    private let field = NSTextField()
    private let status = NSTextField(wrappingLabelWithString: "")
    private let start = NSButton(title: "Start", target: nil, action: nil)
    private let frontTest = NSButton(title: "Test Foreground", target: nil, action: nil)
    private var frontRun: FrontRun?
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
    private var started: TimeInterval = 0
    private var generation = 0
    private var sequence = SequenceGuard([])
    private var focus: FocusEvidence?
    private var prior = "-"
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
        frontTest.target = self
        frontTest.action = #selector(beginFront)
        frontTest.frame = NSRect(x: 12, y: 264, width: 196, height: 36)
        let scroll = NSScrollView(frame: NSRect(x: 16, y: 16, width: 368, height: 238))
        scroll.hasVerticalScroller = true
        summary.isEditable = false
        summary.isSelectable = true
        summary.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        summary.frame.size = scroll.contentSize
        summary.isVerticallyResizable = true
        summary.textContainer?.widthTracksTextView = true
        scroll.documentView = summary
        for view in [status, start, setup, frontTest, field, scroll] { window.contentView?.addSubview(view) }
        let menu = NSMenu()
        let app = menu.addItem(withTitle: "Probe", action: nil, keyEquivalent: "")
        app.submenu = NSMenu()
        app.submenu?.addItem(withTitle: "Quit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        edit.submenu = NSMenu(title: "Edit")
        edit.submenu?.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.submenu?.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = menu
        status.stringValue = "Use a disposable desktop. After choosing a test, leave the mouse and keyboard alone until the summary appears."
        summary.string = "Test Foreground brings two disposable example windows forward in turn and tries clicks, scrolling, selection and typing. Leave the Mac alone until the result appears. Close an example to stop.\n\nCheck Setup opens the test windows without sending input or requiring permissions.\n\nStart runs the full AppKit and SwiftUI tests. Only the two test windows receive edits, keys and control actions. Press Escape in A to interrupt."
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
        NSApp.run()
    }

    @objc private func beginFront() {
        guard !running, frontRun == nil else { return }
        guard AXIsProcessTrusted(), CGPreflightPostEventAccess() else {
            status.stringValue = "Test Foreground needs temporary Accessibility access for Qoo Input Probe."
            return
        }
        let area = NSScreen.screens[0].visibleFrame
        guard area.width >= 836, area.height >= 480 else {
            status.stringValue = "This test needs a desktop at least 836 × 480 points."
            return
        }
        let run = FrontRun()
        frontRun = run
        window.orderOut(nil)
        Task {
            let result = await run.run()
            frontRun = nil
            summary.string = result
            status.stringValue = "Foreground summary selected. Press ⌘C to copy it."
            window.makeKeyAndOrderFront(nil)
            window.makeFirstResponder(summary)
            summary.selectAll(nil)
        }
    }

    @objc private func begin(_ sender: NSButton) {
        guard !running, frontRun == nil else { return }
        setupOnly = sender === setup
        guard setupOnly || AXIsProcessTrusted() else {
            status.stringValue = "Allow Qoo Input Probe in Privacy & Security → Accessibility. Quit and reopen if needed."
            return
        }
        guard NSScreen.screens[0].visibleFrame.width >= 836, NSScreen.screens[0].visibleFrame.height >= 480 else {
            status.stringValue = "This test needs a desktop at least 836 × 480 points."
            return
        }
        frontTest.isEnabled = false
        start.isEnabled = false
        setup.isEnabled = false
        groups = ["appkit", "swiftui"].flatMap { toolkit in
            let steps = toolkit == "appkit" ? Trial.groups : Trial.swiftGroups
            return (setupOnly ? [[Trial.insertFirst]] : steps).map { (toolkit, $0) }
        }
        startup = nil
        field.stringValue = ""
        window.makeFirstResponder(field)
        running = true
        started = ProcessInfo.processInfo.systemUptime
        groupIndex = 0
        generation += 1
        sequence = SequenceGuard([])
        recovering = false
        ax = ("", false)
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        lines = ["Qoo Input Probe build \(build) — macOS \(ProcessInfo.processInfo.operatingSystemVersionString)",
                 "responder=main/other, order=A/controller M/main O/other, AX=order/main/focused/element window, -=unseen"]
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
        if steps.first == .insertFirst { lines.append(toolkit == "appkit" ? "AppKit" : "SwiftUI") }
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
        prior = "-"
        lostA = false
        let name = setupOnly ? "check setup" : step.rawValue
        if sequence.index == 0 && !setupOnly {
            lines.append("Group \(groupIndex + 1) — " + sequence.steps.map(\.rawValue).joined(separator: " → "))
        }
        status.stringValue = "Hands off — \(name)  group \(groupIndex + 1)/\(groups.count)"
        try send(Command.arm(step, tag), to: child.input.fileHandleForWriting)
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self, weak child, tag] in
            guard let self, let child, self.child === child, self.sequence.tag == tag else { return }
            guard step == .menu, self.sequence.inFlight else { self.finish("B timed out"); return }
            self.lines.append("menu timed out, closing B" + (self.focus?.summary ?? ""))
            self.advance(child)
        }
    }

    private func prepareAccessibility(_ step: Trial, child: Child, sample: FixturePoint, token: Int64) async {
        do {
            let result = try await findControl { () throws -> AXUIElement? in
                guard self.child === child, sequence.tag == token, checkFocus() else { throw CancellationError() }
                return try child.lookup(step, at: sample.point)
            }
            guard self.child === child, sequence.tag == token, checkFocus() else { return }
            prior = child.snapshot(controller: UInt32(window.windowNumber))
            guard checkFocus() else { return }
            _ = try sequence.dispatch(token)
            let prefix = "AX tries=\(result.tries) "
            if let hit = result.hit {
                focus = FocusEvidence(sent: ProcessInfo.processInfo.systemUptime)
                let (detail, success) = try child.accessibility(step, hit: hit, sample: sample) {
                    self.child === child && self.sequence.tag == token && self.checkFocus()
                }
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
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self, weak child] in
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
        case let .armed(token, sample):
            guard checkFocus() else { return }
            let step = try sequence.prepare(token)
            if sequence.setupOnly {
                _ = try child.verify(step, at: sample.point)
                lines.append("Ready for edit — no input sent")
                advance(child)
                return
            }
            if step.keyCode == nil {
                Task { [weak self] in
                    await self?.prepareAccessibility(step, child: child, sample: sample, token: token)
                }
            } else {
                prior = child.snapshot(controller: UInt32(window.windowNumber))
                guard checkFocus() else { return }
                _ = try sequence.dispatch(token)
                focus = FocusEvidence(sent: ProcessInfo.processInfo.systemUptime)
                try child.post(step, point: sample.point, tag: token)
                ax = ("posted immediate=" + child.snapshot(controller: UInt32(window.windowNumber)), true)
                measure(child, token: token)
            }
        case let .focus(token, key, active, time) where sequence.inFlight && sequence.tag == token:
            guard focus != nil else { throw ProbeFailure.stopped("B gained focus without dispatch") }
            try focus?.record(window: key, activated: active, at: time)
        case let .measured(token, observation):
            let step = try sequence.complete(token)
            let current = child.snapshot(controller: UInt32(window.windowNumber))
            let kept = !lostA && front(child) == .a && NSApp.isActive && window.isKeyWindow &&
                field.currentEditor() != nil && field.stringValue.isEmpty
            lines.append(observation.line(step, ax: ax.0, succeeded: ax.1, menuStatus: child.menuStatus)
                         + " AX=\(prior)→\(current) Akept=\(kept)" + (focus?.summary ?? ""))
            if sequence.step != nil {
                if focus?.tookFocus != true && kept { try arm(child); return }
                lines.append("Remaining steps in this group skipped — background focus changed")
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
        let elapsed = Int((ProcessInfo.processInfo.systemUptime - started).rounded())
        lines.append("Elapsed \(elapsed) s including countdown")
        status.stringValue = "Summary selected. Press ⌘C to copy it."
        frontTest.isEnabled = true
        start.isEnabled = true
        setup.isEnabled = true
        summary.string = lines.joined(separator: "\n")
        window.makeFirstResponder(summary)
        summary.selectAll(nil)
    }

    func windowDidResignKey(_ notification: Notification) { lostFocus() }
    func applicationDidResignActive(_ notification: Notification) { lostFocus() }
    func windowWillMove(_ notification: Notification) { finish("A moved") }
    func applicationWillTerminate(_ notification: Notification) { frontRun?.cancel(); child?.close() }
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
}
