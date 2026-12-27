import AppKit
import SwiftUI
import UniformTypeIdentifiers
#if QOO_PAIRING
import SystemConfiguration
#endif

@MainActor final class HostMenu: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    private let host = Sharing()
    private let library = AppLibrary()
    private let guide = PermissionGuide()
    private let home = HomeModel()
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let menu = NSMenu()
    private var rows = [HostState.Row: NSMenuItem]()
    private var more = [HostState.More: NSMenuItem]()
    private var window: NSWindow?
    private var automatic = false
    private var quitting = false
    #if QOO_PAIRING
    private let getUpdate = NSMenuItem(title: "Get Newer Version…", action: #selector(openUpdate), keyEquivalent: "")
    private let store = LocalPairs()
    private lazy var setup = PairSetup(
        store: store, computerName: SCDynamicStoreCopyComputerName(nil, nil) as String?
    ) { _ = NSWorkspace.shared.open($0) }
    #endif

    func applicationDidFinishLaunching(_ notification: Notification) {
        guide.beginTrackingBuild()
        let log = WindowLog()
        host.makeWatch = { ShareWatch(log: log.submit) }
        host.beginActivity = {
            let process = ProcessInfo.processInfo
            let token = process.beginActivity(options: .userInitiatedAllowingIdleSystemSleep,
                                              reason: "Sharing selected apps with Qoo")
            return { process.endActivity(token) }
        }
        home.action = { [weak self] action in self?.handle(action) }
        buildMenu()
        rebuild()
        guide.changed = { [weak self] in self?.update() }
        host.changed = { [weak self] in self?.update() }
        for name in [NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.willSleepNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(unavailable),
                                                              name: name, object: nil)
        }
        DistributedNotificationCenter.default().addObserver(
            self, selector: #selector(unavailable), name: Notification.Name("com.apple.screenIsLocked"),
            object: nil, suspensionBehavior: .deliverImmediately)
        automatic = library.readyAtLaunch()
        #if QOO_PAIRING
        log.trial(.launch)
        if automatic { log.trial(.automaticSSH) }
        setup.progress = log.trial
        host.progress = log.trial
        setup.changed = { [weak self] in self?.update() }
        home.setup = setup
        #endif
        if automatic { host.start(apps: library) }
        openHome()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !quitting { openHome() }
        return false
    }

    @objc private func openHome() {
        if let identifier = Bundle.main.bundleIdentifier {
            home.location = HostLocation.hint(running: Bundle.main.bundleURL.resolvingSymlinksInPath(),
                home: FileManager.default.homeDirectoryForCurrentUser.resolvingSymlinksInPath()) { other in
                other.resolvingSymlinksInPath() != Bundle.main.bundleURL.resolvingSymlinksInPath()
                    && Bundle(url: other)?.bundleIdentifier == identifier
            }
        }
        if window == nil {
            let content = NSHostingController(rootView: HostHome(model: home, guide: guide))
            content.sizingOptions = []
            let box = NSWindow(contentViewController: content)
            box.title = "Qoo Mac Host"
            box.styleMask = HostHome.style
            box.contentMinSize = NSSize(width: 500, height: 420)
            box.setContentSize(HostHome.size(apps: home.apps.count, visibleHeight: box.screen?.visibleFrame.height))
            box.isReleasedWhenClosed = false
            box.delegate = self
            box.center()
            window = box
        }
        guard let window else { return }
        #if QOO_PAIRING
        if !window.isVisible && (host.phase == .idle || setup.step == .edit) { setup.discover() }
        #endif
        update()
        NSApp.activate()
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        guide.watch(window)
    }

    func windowDidBecomeKey(_ notification: Notification) {
        if let window { guide.watch(window) }
    }

    func windowWillClose(_ notification: Notification) {
        guide.stopWatching()
        #if QOO_PAIRING
        if host.phase == .idle { setup.cancelPending() }
        #endif
    }

    @objc private nonisolated func unavailable(_ note: Notification) {
        let sleep = note.name == NSWorkspace.willSleepNotification
        let locked = note.name == Notification.Name("com.apple.screenIsLocked")
        Task { @MainActor in
            #if QOO_PAIRING
            self.setup.cancelPending()
            #endif
            self.host.stopListener(locked ? .locked : .unknown, sleep: sleep)
        }
    }

    private func buildMenu() {
        menu.autoenablesItems = false
        menu.delegate = self
        let submenu = NSMenu(title: "More")
        submenu.autoenablesItems = false
        for key in home.state.menu {
            #if QOO_PAIRING
            if key == .quit {
                getUpdate.target = self
                getUpdate.isHidden = true
                menu.addItem(getUpdate)
            }
            #endif
            if key == .open || key == .quit { menu.addItem(.separator()) }
            let row = menu.addItem(withTitle: key.rawValue, action: nil, keyEquivalent: key == .quit ? "q" : "")
            rows[key] = row
            row.target = self
            switch key {
            case .state: row.isEnabled = false
            case .open: row.action = #selector(openHome)
            case .one: row.action = #selector(shareOne)
            case .apps: row.action = #selector(shareApps)
            case .stop: row.action = #selector(end)
            case .more: row.submenu = submenu
            case .quit: row.target = NSApp; row.action = #selector(NSApplication.terminate(_:))
            }
        }
        for key in home.state.more {
            if key == .one || key == .account { submenu.addItem(.separator()) }
            let row = submenu.addItem(withTitle: key.rawValue, action: nil, keyEquivalent: "")
            more[key] = row
            row.target = self
            switch key {
            case .check: row.action = #selector(checkTyping)
            case .awake: row.action = #selector(toggleAwake)
            case .one: row.action = #selector(sshOne)
            case .apps: row.action = #selector(sshApps)
            case .launch: row.action = #selector(toggleLaunch)
            default: row.isEnabled = false
            }
        }
        item.menu = menu
    }

    private func rebuild() {
        let previous = home.apps.count
        home.apps = library.choices.map {
            let app = $0.app
            return HomeModel.App(id: app.bundle, name: Sharing.label(app.name),
                                 icon: NSWorkspace.shared.icon(forFile: app.path),
                                 enabled: $0.enabled, textEdit: InputWindow.eligible(app))
        }
        if previous != home.apps.count, let window, let bounds = window.screen?.visibleFrame {
            let old = HostHome.size(apps: previous, visibleHeight: bounds.height)
            let new = HostHome.size(apps: home.apps.count, visibleHeight: bounds.height)
            // Respect a manual resize. Otherwise grow down from the title bar.
            var frame = window.frame
            if window.contentRect(forFrameRect: frame).height == old.height, old.height != new.height {
                let top = frame.maxY
                frame.size.height += new.height - old.height
                frame.origin.y = max(bounds.minY, top - frame.height)
                window.setFrame(frame, display: true)
            }
        }
        update()
    }

    private func handle(_ action: HomeModel.Action) {
        switch action {
        case .one: shareOne()
        case .apps: shareApps()
        case .add: addApps()
        case .forget: forget()
        case .stop: end()
        case .toggle(let id):
            if let index = library.choices.firstIndex(where: { $0.app.bundle == id }) { toggle(index) }
        case .input:
            if host.allowInput || home.state.canType { host.setAllowInput(!host.allowInput) }
        }
    }

    @objc private func shareOne() { start(apps: false) }
    @objc private func shareApps() { start(apps: true) }

    private func start(apps: Bool) {
        guard host.phase == .idle else { return }
        #if QOO_PAIRING
        guard let site = setup.site, case .saved(let id) = setup.step else { return openHome() }
        let current = { self.host.phase == .idle && self.setup.site == site && self.setup.step == .saved(id) }
        if apps {
            guard PairedApps.prepare(current: current, checked: { self.library.choices.contains(where: { $0.enabled }) },
                choose: { self.addApps() }, screen: { self.guide.report?.screen == true },
                permissions: { self.openHome() }, confirm: { self.confirmApps(site: site.origin) }) else { return }
        } else if let reminder = guide.pairingReminder {
            let alert = NSAlert()
            alert.messageText = "Share one window with \(site.origin)?"
            alert.informativeText = reminder
            alert.addButton(withTitle: "Continue")
            alert.addButton(withTitle: "Cancel")
            guard present(alert) == .alertFirstButtonReturn else { return }
        }
        guard current() else { return }
        guide.confirmedShare()
        host.startDoor(site: site, id: id, store: store, apps: apps ? library : nil)
        #else
        if apps { sshApps() } else { sshOne() }
        #endif
    }

    @objc private func sshOne() { startSSH(apps: false) }
    @objc private func sshApps() { startSSH(apps: true) }
    private func startSSH(apps: Bool) {
        guard host.phase == .idle, !apps || confirmApps() else { return }
        #if QOO_PAIRING
        setup.cancelPending()
        #endif
        host.start(apps: apps ? library : nil)
    }

    @objc private func addApps() {
        let panel = NSOpenPanel()
        panel.directoryURL = URL(fileURLWithPath: "/Applications")
        panel.allowedContentTypes = [.applicationBundle]
        panel.allowsMultipleSelection = true
        panel.message = "Choose apps, then review which ones to allow."
        panel.prompt = "Add"
        NSApp.activate()
        guard panel.runModal() == .OK else { return }
        let selected = panel.urls.compactMap(SharedApp.read)
        let missed = selected.count != panel.urls.count
        if !selected.isEmpty {
            let alert = NSAlert()
            alert.messageText = "Allow these apps?"
            let names = selected.map { Sharing.label($0.name) }.joined(separator: ", ")
            let when = host.sharingApps ? "now" : "when you start app sharing"
            alert.informativeText = names + "\n\nViewers can open these apps and see all their windows, including new ones, " + when + ". This replaces any earlier choice for the same bundle." + inputNotice
            alert.addButton(withTitle: "Allow These Apps")
            alert.addButton(withTitle: "Add Without Allowing")
            alert.addButton(withTitle: "Cancel")
            let answer = present(alert)
            guard answer == .alertFirstButtonReturn || answer == .alertSecondButtonReturn else { return }
            for app in selected { library.add(app, enabled: answer == .alertFirstButtonReturn) }
        }
        rebuild()
        host.appsChanged()
        if missed { explain("Some apps could not be verified", "Choose signed applications other than this host.") }
    }

    // A status-item action can arrive while another app is active.
    @discardableResult
    private func present(_ alert: NSAlert) -> NSApplication.ModalResponse {
        if !NSApp.isActive { NSApp.activate() }
        return alert.runModal()
    }

    private func explain(_ title: String, _ message: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        present(alert)
    }

    @objc private func forget() {
        library.forgetUnchecked()
        rebuild()
    }

    @objc private func toggle(_ index: Int) {
        guard library.choices.indices.contains(index) else { return }
        let choice = library.choices[index]
        if !choice.enabled {
            library.watch?.mark(.signature)
            guard choice.app.matches() else {
                explain("App unavailable", "Select this app again if it moved or its signature changed.")
                return
            }
            if host.sharingApps && !confirm([choice.app]) { return }
        }
        library.toggle(index)
        rebuild()
        host.appsChanged()
    }

    private var inputNotice: String {
        host.inputStatus == .allowed
            ? " The connected viewer can also edit shared TextEdit documents while TextEdit is in the background."
            : " Typing and clicking in shared TextEdit documents require a separate switch on this Mac."
    }

    private func confirm(_ apps: [SharedApp], site: String? = nil) -> Bool {
        #if QOO_PAIRING
        let site = site ?? host.doorOrigin
        #endif
        let alert = NSAlert()
        alert.messageText = site.map { "Share these apps and all their windows with \($0)?" }
            ?? "Share these apps and all their windows?"
        let names = apps.map { Sharing.label($0.name) }.joined(separator: ", ")
        let audience = site == nil ? "Viewers using this Mac account" : "People on the shared qoo desktop"
        alert.informativeText = names + "\n\n" + audience + " can list and open these apps. With Screen Recording access they can see all their windows, including ones opened later. Sharing stays on after a viewer disconnects." + inputNotice
        if site != nil, host.phase == .idle, let reminder = guide.pairingReminder {
            alert.informativeText += "\n\n" + reminder
        }
        alert.addButton(withTitle: "Allow")
        alert.addButton(withTitle: "Cancel")
        return present(alert) == .alertFirstButtonReturn
    }

    private func confirmApps(site: String? = nil) -> Bool {
        let apps = library.allowed
        guard !apps.isEmpty, apps.count == library.choices.filter(\.enabled).count else {
            explain("Check the app list", "Check at least one available app. Uncheck or replace apps that have moved or changed identity.")
            return false
        }
        return confirm(apps, site: site)
    }

    @objc private func toggleLaunch() {
        if library.shareOnLaunch {
            library.setLaunchApps([])
        } else {
            let apps = library.allowed
            guard !apps.isEmpty, apps.count == library.choices.filter(\.enabled).count else {
                explain("Check the app list", "Choose at least one app and remove unavailable apps first.")
                return
            }
            let alert = NSAlert()
            alert.messageText = "Automatically share these apps via SSH every time Qoo Mac Host opens?"
            let names = library.launchMenu.details ?? ""
            alert.informativeText = names + "\n\nViewers using this Mac account can list and open these apps and see all their windows with Screen Recording access. Sharing starts view only. Stop Sharing lasts until the next launch. Changing the checked apps turns this setting off."
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Share on Launch")
            guard present(alert) == .alertSecondButtonReturn else { return }
            library.setLaunchApps(apps)
        }
        update()
    }

    @objc private func toggleAwake() {
        if !host.keepAwake {
            let alert = NSAlert()
            alert.messageText = "Keep the display awake while a viewer is connected?"
            alert.informativeText = "This can leave the Mac unlocked and visible longer and use more battery. Locking the Mac still stops sharing. The setting resets when you quit."
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Keep Awake")
            guard present(alert) == .alertSecondButtonReturn else { return }
        }
        host.setKeepAwake(!host.keepAwake)
    }

    @objc private func checkTyping() { host.checkTyping() }
    func menuWillOpen(_ menu: NSMenu) { guide.recheck(); update() }
    @objc private func end() { host.stop() }

    #if QOO_PAIRING
    @objc private func openUpdate() {
        if let url = host.updatePage(site: setup.site, id: setup.savedID) { NSWorkspace.shared.open(url) }
    }
    #endif

    private func update() {
        let stopped = !home.state.idle && host.phase == .idle
        if stopped { automatic = false }
        var state = HostState(phase: host.phase)
        state.access = guide.report
        state.automatic = automatic
        state.sharingApps = host.sharingApps
        state.connected = host.viewer != nil
        state.expired = host.catalogExpired
        state.fault = host.problem
        state.count = home.apps.filter(\.enabled).count
        state.hasTextEdit = home.apps.contains { $0.enabled && $0.textEdit }
        state.ssh = !state.idle
        #if QOO_PAIRING
        state.pairing = true
        if let retry = host.pairingRetry {
            if setup.site == retry.site, setup.savedID == retry.id {
                state.retry = retry.apps ? .apps : .one
            } else { state.fault = nil }
        }
        state.ssh = !state.idle && host.doorOrigin == nil
        state.checkingSite = setup.checkingSite
        if let id = setup.savedID {
            state.origin = setup.site?.origin
            state.suffix = String(id.suffix(6))
        }
        if let origin = host.doorOrigin { state.origin = origin }
        state.updatePage = host.updatePage(site: setup.site, id: setup.savedID)
        state.warnAboutAccess = state.updatePage != nil && !BuildAccess.developerID
        getUpdate.isHidden = state.updatePage == nil
        #endif
        state.allowed = host.allowInput
        if state != home.state { home.state = state }
        if state.allowed && !state.canType { host.setAllowInput(false) }
        let button = item.button
        button?.image = NSImage(systemSymbolName: state.idle ? "macwindow" : "rectangle.inset.filled.and.person.filled",
                                accessibilityDescription: "Qoo Mac Host")
        button?.imagePosition = .imageLeading
        button?.title = state.idle ? " Qoo" : " Qoo · Sharing"
        if host.checkingTyping { button?.title = " Qoo · Switch apps now" }
        else if host.typingReport != nil { button?.title = " Qoo · Check ready" }
        button?.toolTip = state.detail
        rows[.state]?.title = state.title
        rows[.state]?.toolTip = state.detail
        rows[.one]?.isEnabled = state.canStart
        rows[.one]?.toolTip = state.oneReason
        rows[.apps]?.isEnabled = state.canStartApps
        rows[.apps]?.toolTip = state.appsReason
        rows[.stop]?.isEnabled = state.canStop
        more[.check]?.isEnabled = host.canCheckTyping && !host.checkingTyping
        more[.check]?.toolTip = "Click another app within three seconds, then reopen More for the result."
        more[.report]?.title = host.typingReport ?? (host.checkingTyping ? "Checking…" : "No typing check yet")
        more[.awake]?.state = host.keepAwake ? .on : .off
        more[.one]?.isEnabled = state.idle
        more[.apps]?.isEnabled = state.idle && state.count > 0
        more[.launch]?.state = library.shareOnLaunch ? .on : .off
        more[.launch]?.toolTip = library.launchMenu.details
        more[.launch]?.isEnabled = library.shareOnLaunch || state.count > 0
        more[.account]?.title = "Local account · \(NSUserName())"
        more[.viewer]?.title = host.viewer.map { "Viewer reports · " + $0 } ?? "No viewer connected"
        more[.selection]?.title = host.selection ?? (state.sharingApps ? state.title : "No window selected")
        if stopped && quitting { NSApp.reply(toApplicationShouldTerminate: true) }
        #if QOO_PAIRING
        if stopped && !quitting && host.pairingRetry == nil { setup.discover() }
        #endif
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        quitting = true
        guide.stopWatching()
        #if QOO_PAIRING
        setup.reset()
        #endif
        guard host.phase != .idle else { return .terminateNow }
        host.stop()
        return .terminateLater
    }
}

guard Bundle.main.bundleIdentifier == "com.halfsteady.qoo.mac-host" else { exit(2) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.mainMenu = HostCommands.menu()
let delegate = HostMenu()
app.delegate = delegate
withExtendedLifetime(delegate) { app.run() }
