import AppKit
import SwiftUI

@MainActor private func fixture(_ title: String, _ width: CGFloat = 420) -> NSWindow {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 170),
                          styleMask: [.titled, .closable], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.title = title
    window.center()
    return window
}

@MainActor private final class Transients: NSObject {
    let host = fixture("qoo — inspect transient windows", 540)
    let popover = NSPopover()
    let dialog = fixture("qoo — independent dialog")
    var previous = Set<String>()
    var observation: Timer?

    func show() {
        for (i, name) in ["Menu", "Popover", "Sheet", "Dialog", "Quit"].enumerated() {
            let button = NSButton(title: name, target: self, action: #selector(open(_:)))
            button.frame = NSRect(x: 10 + i * 105, y: 60, width: 100, height: 32)
            host.contentView?.addSubview(button)
        }
        host.makeKeyAndOrderFront(nil)
        let timer = Timer(timeInterval: 0.1, target: self, selector: #selector(inspect),
                          userInfo: nil, repeats: true)
        observation = timer
        RunLoop.main.add(timer, forMode: .common)
    }

    @objc private func open(_ sender: NSButton) {
        reportLine("requested=\(sender.title) source=\(host.windowNumber)")
        switch sender.title {
        case "Menu":
            let menu = NSMenu()
            menu.addItem(withTitle: "Sample item", action: nil, keyEquivalent: "")
            menu.popUp(positioning: nil, at: NSPoint(x: 0, y: 0), in: sender)
        case "Popover":
            let vc = NSViewController()
            vc.view = NSTextField(labelWithString: "qoo sample popover")
            popover.behavior = .transient
            popover.contentViewController = vc
            popover.contentSize = NSSize(width: 180, height: 52)
            popover.show(relativeTo: sender.bounds, of: sender, preferredEdge: .maxY)
        case "Sheet":
            let alert = NSAlert()
            alert.messageText = "qoo sample sheet"
            alert.beginSheetModal(for: host)
        case "Dialog": dialog.makeKeyAndOrderFront(nil)
        default: host.close()
        }
    }

    @objc private func inspect() {
        if !host.isVisible {
            observation?.invalidate()
            dialog.close()
            if bundledProbe { ProbeApp.shared.finish("Popup test closed.") }
            else { NSApp.terminate(nil) }
            return
        }
        // NSApp.windows is fixture ground truth. Report only our process's
        // WindowServer entries and never read titles or log screen locations.
        let list = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID)
            as? [[String: Any]] ?? []
        var current = Set<String>()
        for entry in list where entry[kCGWindowOwnerPID as String] as? pid_t == getpid() {
            guard let number = entry[kCGWindowNumber as String] as? Int,
                  let layer = entry[kCGWindowLayer as String] as? Int else { continue }
            let w = NSApp.window(withWindowNumber: number)
            let parent = w?.sheetParent ?? w?.parent
            current.insert("id=\(number) layer=\(layer) appkit=\(w != nil) parent=\(parent?.windowNumber ?? 0)")
        }
        for row in previous.subtracting(current).sorted() { reportLine("- \(row)") }
        for row in current.subtracting(previous).sorted() { reportLine("+ \(row)") }
        previous = current
    }
}

// B reports only its window number, probe event tags and action flags.
// Never log typed text or monitor input outside these two processes.
private let tagBase: Int64 = 0x514f0000

@MainActor private final class Target: NSObject, NSTextFieldDelegate, NSWindowDelegate, NSApplicationDelegate {
    let window = fixture("qoo B — target")
    private var value = ""
    private var monitor: Any?
    func show(swiftUI: Bool) {
        NSApp.delegate = self
        window.delegate = self
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .leftMouseDown]) { event in
            let tag = event.cgEvent?.getIntegerValueField(.eventSourceUserData) ?? 0
            if tag > tagBase && tag <= tagBase + 65535 {
                print("B tag=\(tag)")
            } else {
                print("B untagged input")
            }
            return event
        }
        let button = NSButton(title: "B — test button", target: self, action: #selector(pressed))
        button.frame = NSRect(x: 80, y: 100, width: 260, height: 36)
        window.contentView?.addSubview(button)
        let field: NSView
        if swiftUI {
            let binding = Binding<String>(get: { [weak self] in self?.value ?? "" }, set: { [weak self] new in
                self?.changed(new)
            })
            field = NSHostingView(rootView: TextField("B — test field", text: binding))
        } else {
            let text = NSTextField()
            text.placeholderString = "B — test field"
            text.delegate = self
            field = text
        }
        field.frame = NSRect(x: 45, y: 35, width: 330, height: 32)
        window.contentView?.addSubview(field)
        let origin = window.frame.origin
        window.setFrameOrigin(NSPoint(x: origin.x + 225, y: origin.y))
        window.orderFrontRegardless()
        print("ready \(window.windowNumber)")
        DispatchQueue.main.asyncAfter(deadline: .now() + 300) { exit(0) }
    }
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    func windowDidBecomeKey(_ notification: Notification) { print("B key") }
    func applicationDidBecomeActive(_ notification: Notification) { print("B active") }
    @objc func pressed() { print("B button=true") }
    func controlTextDidChange(_ notification: Notification) {
        if let field = notification.object as? NSTextField { changed(field.stringValue) }
    }
    private func changed(_ new: String) {
        guard new != value else { return }
        print("B changed marker=\(new == value + "q")")
        value = new
    }
}

struct InputTrial {
    let name: String
    let tag: Int64
    var sent = false
    var tagged = false
    var action = false
    var disturbed = false
    var lostFocus = false
    var targetFocused = false
    var wentToA = false

    mutating func foregroundEvent(_ receivedTag: Int64) {
        if sent && receivedTag == tag { wentToA = true }
        else { disturbed = true }
    }

    mutating func observe(_ line: String) {
        if line == "B untagged input" { disturbed = true }
        if line == "B tag=\(tag)" && sent { tagged = true }
        if sent && (line == "B key" || line == "B active") { targetFocused = true }
        if line == (name == "Key B" ? "B changed marker=true" : "B button=true") {
            if sent && (name == "AX press" || tagged) { action = true }
            else { disturbed = true }
        }
    }

    var result: String {
        if wentToA { return "went to A" }
        if disturbed { return "inconclusive" }
        if !sent { return "cancelled" }
        if lostFocus && targetFocused { return "took the focus" }
        if lostFocus || targetFocused { return "inconclusive" }
        return action ? "confirmed" : "unconfirmed"
    }
}

func testInputReports() throws {
    var key = InputTrial(name: "Key B", tag: 41, sent: true)
    key.observe("B tag=41")
    guard key.result == "unconfirmed" else { throw ProbeError("Tag alone confirmed a key") }
    key.observe("B changed marker=true")
    guard key.result == "confirmed" else { throw ProbeError("Missing key confirmation") }
    var diverted = key
    diverted.foregroundEvent(41)
    guard diverted.result == "went to A" else { throw ProbeError("Missed wrong target") }
    key.lostFocus = true
    guard key.result == "inconclusive" else { throw ProbeError("Unexplained focus loss") }
    key.observe("B key")
    guard key.result == "took the focus" else { throw ProbeError("Missed focus transfer") }
    key.disturbed = true
    guard key.result == "inconclusive" else { throw ProbeError("Ignored disturbance") }
    for line in ["B untagged input", "B tag=40", "B tag=41"] {
        var click = InputTrial(name: "Click B", tag: 41, sent: true)
        click.observe(line)
        click.observe("B button=true")
        guard click.result == (line == "B tag=41" ? "confirmed" : "inconclusive") else {
            throw ProbeError("Misattributed button press")
        }
    }
    var ax = InputTrial(name: "AX press", tag: 42)
    guard ax.result == "cancelled" else { throw ProbeError("Unsent press") }
    ax.sent = true
    guard ax.result == "unconfirmed" else { throw ProbeError("AX success without an action") }
    ax.observe("B button=true")
    guard ax.result == "confirmed" else { throw ProbeError("Missing AX action") }
    print("PASS simulated input reports, untagged clicks, disturbance and AX confirmation")
}

@MainActor private final class Focus: NSObject, NSWindowDelegate {
    let window = fixture("qoo A — foreground")
    let field = NSTextField()
    let child = Process()
    let pipe = Pipe()
    var target: CGWindowID = 0
    var lost = false
    private var trialState: InputTrial?
    private var controls = [NSButton]()
    private let hint = NSTextField(labelWithString: "Waiting for B…")
    private var monitor: Any?
    private var closed = false

    private func childClosed() {
        guard !closed else { return }
        target = 0
        controls.forEach { $0.isEnabled = false }
        hint.stringValue = "B closed. Close A and start again."
        if trialState != nil { reportLine("Trial interrupted — B closed.") }
        trialState = nil
        reportLine(hint.stringValue)
    }

    func show(kind: String) throws {
        child.executableURL = Bundle.main.executableURL
        child.arguments = ["fixture", kind]
        child.standardOutput = pipe
        try child.run()
        // Wait off the UI thread. Only the child can write this anonymous pipe.
        let reader = pipe.fileHandleForReading
        DispatchQueue.global().async {
            var pending = Data()
            while true {
                let data = reader.availableData
                if data.isEmpty { break }
                pending.append(data)
                while let end = pending.firstIndex(of: 10) {
                    let output = String(decoding: pending[..<end], as: UTF8.self)
                    pending.removeSubrange(...end)
                    DispatchQueue.main.async { [self] in
                        guard !closed else { return }
                        if target == 0, output.hasPrefix("ready "),
                           let id = UInt32(output.dropFirst(6)) {
                            target = id
                            hint.stringValue = "Click B’s empty field, then Key B here."
                            controls.forEach { $0.isEnabled = true }
                        }
                        trialState?.observe(output)
                        reportLine(output)
                    }
                }
            }
            DispatchQueue.main.async { [self] in childClosed() }
        }
        let origin = window.frame.origin
        window.setFrameOrigin(NSPoint(x: origin.x - 225, y: origin.y))
        field.frame = NSRect(x: 30, y: 25, width: 360, height: 32)
        field.placeholderString = "A keeps focus here. Leave this field empty."
        window.contentView?.addSubview(field)
        hint.frame = NSRect(x: 12, y: 134, width: 396, height: 26)
        hint.font = .boldSystemFont(ofSize: 16)
        hint.alignment = .center
        window.contentView?.addSubview(hint)
        for (i, name) in ["Key B", "Click B", "Click B ID", "AX press"].enumerated() {
            let button = NSButton(title: name, target: self, action: #selector(trial(_:)))
            button.frame = NSRect(x: 6 + i * 102, y: 95, width: 102, height: 34)
            button.isEnabled = false
            controls.append(button)
            window.contentView?.addSubview(button)
        }
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .leftMouseDown]) { [weak self] event in
            let tag = event.cgEvent?.getIntegerValueField(.eventSourceUserData) ?? 0
            MainActor.assumeIsolated { self?.trialState?.foregroundEvent(tag) }
            return event
        }
        window.delegate = self
        window.makeKeyAndOrderFront(nil)
    }

    func windowDidResignKey(_ notification: Notification) { lost = true }
    func windowWillClose(_ notification: Notification) {
        closed = true
        if let monitor { NSEvent.removeMonitor(monitor) }
        trialState = nil
        target = 0
        if child.isRunning { child.terminate() }
        if bundledProbe { ProbeApp.shared.finish("Input test closed.") }
        else { NSApp.terminate(nil) }
    }

    @objc func trial(_ sender: NSButton) {
        guard trialState == nil, target != 0, child.isRunning else { return }
        controls.forEach { $0.isEnabled = false }
        hint.stringValue = "Hands off for 3 seconds…"
        lost = false
        window.makeFirstResponder(field)
        let test = sender.title
        let tag = tagBase + Int64.random(in: 1...65535)
        trialState = InputTrial(name: test, tag: tag)
        reportLine("armed=\(test) tag=\(tag) delay=2s")
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [self] in
            guard trialState != nil else { return }
            defer {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in
                    guard var trial = trialState else { return }
                    let editing = field.currentEditor() != nil
                    trial.lostFocus = lost || !window.isKeyWindow
                    if (!editing && !trial.lostFocus) || !child.isRunning { trial.disturbed = true }
                    reportLine("\(test) result=\(trial.result) action=\(trial.action) " +
                               "B focused=\(trial.targetFocused) " +
                               "A lost-key=\(lost) key=\(window.isKeyWindow) editing=\(editing)")
                    hint.stringValue = "\(test) — \(trial.result). Ready."
                    trialState = nil
                    controls.forEach { $0.isEnabled = child.isRunning }
                }
            }
            guard trialState?.disturbed == false, !lost, NSApp.isActive, window.isKeyWindow, field.currentEditor() != nil,
                  child.isRunning, AXIsProcessTrusted(), let bounds = targetBounds() else {
                reportLine("cancelled — verify both fixtures and focus A")
                return
            }
            let pid = child.processIdentifier
            let point = CGPoint(x: bounds.midX, y: bounds.maxY - 118)
            switch test {
            case "Click B", "Click B ID":
                trialState?.sent = true
                for type in [CGEventType.leftMouseDown, .leftMouseUp] {
                    let event = CGEvent(mouseEventSource: nil, mouseType: type,
                                        mouseCursorPosition: point, mouseButton: .left)
                    event?.flags = []
                    event?.setIntegerValueField(.eventSourceUserData, value: tag)
                    event?.setIntegerValueField(.mouseEventClickState, value: 1)
                    if test == "Click B ID" {
                        event?.setIntegerValueField(.mouseEventWindowUnderMousePointer, value: Int64(target))
                        event?.setIntegerValueField(.mouseEventWindowUnderMousePointerThatCanHandleThisEvent,
                                                    value: Int64(target))
                    }
                    event?.postToPid(pid)
                }
            case "Key B":
                trialState?.sent = true
                for down in [true, false] {
                    let event = CGEvent(keyboardEventSource: nil, virtualKey: 12, keyDown: down)
                    event?.flags = []
                    event?.setIntegerValueField(.eventSourceUserData, value: tag)
                    event?.keyboardSetUnicodeString(stringLength: 1, unicodeString: [0x71])
                    event?.postToPid(pid)
                }
            default:
                var hit: AXUIElement?
                let app = AXUIElementCreateApplication(pid)
                var owner: pid_t = 0
                guard AXUIElementCopyElementAtPosition(app, Float(point.x), Float(point.y), &hit) == .success,
                      let hit, AXUIElementGetPid(hit, &owner) == .success, owner == pid else {
                    reportLine("AX hit unavailable")
                    return
                }
                let status = AXUIElementPerformAction(hit, kAXPressAction as CFString)
                trialState?.sent = status == .success
                reportLine("AX press status=\(status.rawValue)")
            }
        }
    }

    private func targetBounds() -> CGRect? {
        guard let rows = CGWindowListCopyWindowInfo([.optionIncludingWindow], target) as? [[String: Any]],
              let row = rows.first, row[kCGWindowOwnerPID as String] as? pid_t == child.processIdentifier,
              row[kCGWindowIsOnscreen as String] as? Bool == true,
              let bounds = row[kCGWindowBounds as String] as? NSDictionary else { return nil }
        return CGRect(dictionaryRepresentation: bounds)
    }
}

@MainActor func showFixture(mode: String, kind: String) throws -> NSObject {
    if mode == "focus" && !AXIsProcessTrusted() { throw ProbeError("Accessibility is required for focus") }
    setbuf(stdout, nil)
    let owner: NSObject
    if mode == "focus" {
        let focus = Focus()
        try focus.show(kind: kind)
        owner = focus
    } else if mode == "fixture" {
        let target = Target()
        target.show(swiftUI: kind == "swiftui")
        owner = target
    } else {
        let transients = Transients()
        transients.show()
        owner = transients
    }
    return owner
}

@MainActor func runWindows(mode: String, kind: String = "") throws {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let owner = try showFixture(mode: mode, kind: kind)
    withExtendedLifetime(owner) { app.run() }
}
