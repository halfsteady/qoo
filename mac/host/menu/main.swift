import AppKit

@MainActor final class HostMenu: NSObject, NSApplicationDelegate {
    private let host = Sharing()
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let menu = NSMenu()
    private let state = NSMenuItem()
    private let account = NSMenuItem()
    private let viewer = NSMenuItem()
    private let selection = NSMenuItem()
    private let error = NSMenuItem()
    private let start = NSMenuItem(title: "Start Sharing…", action: #selector(begin), keyEquivalent: "")
    private let stop = NSMenuItem(title: "Stop Sharing", action: #selector(end), keyEquivalent: "")
    private var quitting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        menu.autoenablesItems = false
        for row in [state, account, viewer, selection, error] {
            row.isEnabled = false
            menu.addItem(row)
        }
        menu.addItem(.separator())
        for row in [start, stop] {
            row.target = self
            menu.addItem(row)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Qoo Mac Host", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = menu
        host.changed = { [weak self] in self?.update() }
        update()
    }

    @objc private func begin() { host.start() }
    @objc private func end() { host.stop() }

    private func update() {
        let idle = host.phase == .idle
        let connected = [.connected, .choosing, .sharing].contains(host.phase)
        let active = host.phase == .sharing
        let icon = active ? "rectangle.inset.filled.and.person.filled" : "macwindow"
        let button = item.button
        button?.image = NSImage(systemSymbolName: icon, accessibilityDescription: "Qoo Mac Host")
        button?.imagePosition = .imageLeading
        button?.title = active ? " Qoo · Sharing" : " Qoo"
        button?.toolTip = "Qoo Mac Host — \(host.phase.rawValue)"
        state.title = host.phase.rawValue
        account.isHidden = !connected
        account.title = "Local account · \(NSUserName())"
        viewer.isHidden = host.viewer == nil
        viewer.title = "Viewer reports · \(host.viewer ?? "")"
        selection.title = host.selection ?? "No window shared"
        selection.isHidden = idle
        error.isHidden = host.problem == nil
        error.title = host.problem ?? ""
        start.isHidden = !idle
        stop.isHidden = idle
        stop.isEnabled = host.phase != .stopping
        if idle && quitting { NSApp.reply(toApplicationShouldTerminate: true) }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard host.phase != .idle else { return .terminateNow }
        quitting = true
        host.stop()
        return .terminateLater
    }
}

guard Bundle.main.bundleIdentifier == "com.halfsteady.qoo.mac-host" else { exit(2) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = HostMenu()
app.delegate = delegate
withExtendedLifetime(delegate) { app.run() }
