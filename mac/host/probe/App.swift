import AppKit

// The app itself owns the protected operations. Only the disposable B
// process is separate. Tests never start in response to a permission change.
@MainActor final class ProbeApp: NSObject, NSWindowDelegate {
    static let shared = ProbeApp()
    private lazy var window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 650, height: 380),
                                  styleMask: [.titled, .closable, .miniaturizable],
                                  backing: .buffered, defer: false)
    private lazy var status = NSTextField(labelWithString: "")
    private lazy var results = NSTextView()
    private var buttons = [NSButton]()
    private var active: NSObject?

    func run() {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let menu = NSMenu()
        let item = menu.addItem(withTitle: "Qoo Probe", action: nil, keyEquivalent: "")
        item.submenu = NSMenu()
        item.submenu?.addItem(withTitle: "Quit Qoo Probe", action: #selector(NSApplication.terminate(_:)),
                              keyEquivalent: "q")
        let edit = menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        edit.submenu = NSMenu(title: "Edit")
        edit.submenu?.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.submenu?.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        app.mainMenu = menu
        window.title = "Qoo Probe"
        window.delegate = self
        window.isReleasedWhenClosed = false
        status.frame = NSRect(x: 18, y: 336, width: 480, height: 24)
        window.contentView?.addSubview(status)
        let refresh = NSButton(title: "Recheck", target: self, action: #selector(refreshStatus))
        refresh.frame = NSRect(x: 516, y: 330, width: 118, height: 34)
        window.contentView?.addSubview(refresh)
        for (i, title) in ["AppKit input", "SwiftUI input", "Capture", "Popups"].enumerated() {
            let button = NSButton(title: title, target: self, action: #selector(start(_:)))
            button.frame = NSRect(x: 12 + 156 * i, y: 285, width: 154, height: 36)
            button.tag = i
            buttons.append(button)
            window.contentView?.addSubview(button)
        }
        let scroll = NSScrollView(frame: NSRect(x: 18, y: 18, width: 614, height: 256))
        scroll.hasVerticalScroller = true
        results.isEditable = false
        results.isSelectable = true
        results.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        results.frame.size = scroll.contentSize
        results.autoresizingMask = .width
        results.isVerticallyResizable = true
        results.textContainer?.widthTracksTextView = true
        scroll.documentView = results
        window.contentView?.addSubview(scroll)
        log("Use a disposable desktop. Only run one test at a time.")
        log("Grant Qoo Probe access in System Settings → Privacy & Security.")
        log("Input uses Accessibility. Capture uses Screen & System Audio Recording.")
        log("Recheck after granting access. Quit and reopen if needed.")
        refreshStatus()
        window.center()
        window.makeKeyAndOrderFront(nil)
        app.activate()
        app.run()
    }

    func log(_ line: String) {
        results.textStorage?.append(NSAttributedString(string: line + "\n", attributes: [
            .font: NSFont.monospacedSystemFont(ofSize: 12, weight: .regular),
            .foregroundColor: NSColor.textColor
        ]))
        results.scrollToEndOfDocument(nil)
    }

    @objc private func refreshStatus() {
        let ax = AXIsProcessTrusted()
        let screen = CGPreflightScreenCaptureAccess()
        status.stringValue = "Accessibility \(ax ? "allowed" : "off")     Screen Recording \(screen ? "allowed" : "off")"
        for (button, enabled) in zip(buttons, [ax, ax, screen, true]) {
            button.isEnabled = active == nil && enabled
        }
    }

    @objc private func start(_ sender: NSButton) {
        guard active == nil else { return }
        do {
            switch sender.tag {
            case 0, 1:
                log(sender.tag == 0 ? "AppKit input" : "SwiftUI input")
                log("Click B’s empty field once. In A choose Key B, Click B, Click B ID, then AX press.")
                log("After each choice leave the mouse and keyboard alone until A says Ready.")
                active = try showFixture(mode: "focus", kind: sender.tag == 0 ? "appkit" : "swiftui")
            case 2:
                guard CGPreflightScreenCaptureAccess() else { refreshStatus(); return }
                log("Leave the pattern alone for 16 seconds. Only switch Spaces during the manual interval.")
                let capture = Capture()
                active = capture
                Task {
                    do { try await capture.start(screen: nil) }
                    catch { capture.finish("Capture failed — \(error)") }
                }
            default:
                log("Open Menu, Popover, Sheet and Dialog in turn. Leave each open for a second, then dismiss it.")
                active = try showFixture(mode: "windows", kind: "")
            }
            refreshStatus()
        } catch {
            log(String(describing: error))
            refreshStatus()
        }
    }

    func finish(_ message: String) {
        log(message)
        active = nil
        refreshStatus()
        window.makeKeyAndOrderFront(nil)
    }

    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
}

let bundledProbe = Bundle.main.bundleIdentifier == "com.halfsteady.qoo.probe"

@MainActor func reportLine(_ line: String) {
    if bundledProbe { ProbeApp.shared.log(line) }
    else { print(line) }
}
