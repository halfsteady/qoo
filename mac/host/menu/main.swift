import AppKit
import UniformTypeIdentifiers

@MainActor final class HostMenu: NSObject, NSApplicationDelegate, NSMenuDelegate {
    #if QOO_PAIRING
    private let pairing = PairWindow()
    private let paired = NSMenuItem(title: "Pair or Share via qoo…", action: #selector(pairMac), keyEquivalent: "")
    @objc private func pairMac() {
        if host.phase == .idle { pairing.show() }
    }
    #endif
    private let host = Sharing()
    private let library = AppLibrary()
    private let guide = PermissionGuide()
    private let permissions = NSMenuItem(title: "Permissions…", action: #selector(showGuide), keyEquivalent: "")
    private let choices = NSMenu(title: "Apps")
    private let choose = NSMenuItem(title: "Apps", action: nil, keyEquivalent: "")
    private let input = NSMenuItem(title: "Allow typing and clicking from qoo",
                                   action: #selector(toggleInput), keyEquivalent: "")
    private let hint = NSMenuItem()
    private let check = NSMenuItem(title: "Check Typing…", action: #selector(checkTyping), keyEquivalent: "")
    private let report = NSMenuItem()
    private let awake = NSMenuItem(title: "Keep Display Awake While Connected",
                                   action: #selector(toggleAwake), keyEquivalent: "")
    private let onLaunch = NSMenuItem(title: "", action: #selector(toggleLaunch), keyEquivalent: "")
    private let startApps = NSMenuItem(title: "Start App Sharing…", action: #selector(beginApps), keyEquivalent: "")
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let menu = NSMenu()
    private let state = NSMenuItem()
    private let account = NSMenuItem()
    private let viewer = NSMenuItem()
    private let selection = NSMenuItem()
    private let error = NSMenuItem()
    private let start = NSMenuItem(title: "Share One Window…", action: #selector(begin), keyEquivalent: "")
    private let stop = NSMenuItem(title: "Stop Sharing", action: #selector(end), keyEquivalent: "")
    private var quitting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let log = WindowLog()
        host.makeWatch = { ShareWatch(log: log.submit) }
        host.beginActivity = {
            let process = ProcessInfo.processInfo
            let token = process.beginActivity(options: .userInitiatedAllowingIdleSystemSleep,
                                              reason: "Sharing selected apps with Qoo")
            return { process.endActivity(token) }
        }
        menu.autoenablesItems = false
        menu.delegate = self
        guide.changed = { [weak self] in self?.update() }
        for row in [state, account, viewer, selection, error, hint, report] { row.isEnabled = false }
        choose.submenu = choices
        choices.autoenablesItems = false
        rebuild()
        for row in [state, error, report, permissions, choose, startApps, stop, input, check] {
            row.target = self
            menu.addItem(row)
        }
        let more = NSMenu(title: "More")
        more.autoenablesItems = false
        #if QOO_PAIRING
        start.title = "Share One Window via SSH…"
        startApps.title = "Start App Sharing via SSH…"
        paired.target = self
        menu.addItem(paired)
        pairing.share = { [weak self] site, id, store, apps in
            guard let self, self.host.phase == .idle else { return false }
            let current = {
                self.host.phase == .idle && self.pairing.reviewing(site, id: id)
            }
            if apps {
                let ready = PairedApps.prepare(current: current,
                    checked: { self.library.choices.contains(where: { $0.enabled }) },
                    choose: { self.addApps() },
                    screen: { self.guide.report?.screen == true },
                    permissions: {
                        self.guide.backToPairing = { [weak self] in
                            guard let self, self.host.phase == .idle,
                                  self.pairing.reviewing(site, id: id) else { return }
                            self.pairing.show()
                        }
                        self.guide.show()
                    },
                    confirm: { self.confirmApps(site: site.origin) })
                guard ready else { return false }
            }
            guard current() else { return false }
            self.host.startDoor(site: site, id: id, store: store, apps: apps ? self.library : nil)
            return true
        }
        #endif
        for row in [start, onLaunch, awake, account, viewer, selection, hint] {
            row.target = self
            more.addItem(row)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "More", action: nil, keyEquivalent: "").submenu = more
        menu.addItem(withTitle: "Quit Qoo Mac Host", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = menu
        host.changed = { [weak self] in self?.update() }
        for name in [NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.willSleepNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(unavailable),
                                                              name: name, object: nil)
        }
        DistributedNotificationCenter.default().addObserver(
            self, selector: #selector(unavailable), name: Notification.Name("com.apple.screenIsLocked"),
            object: nil, suspensionBehavior: .deliverImmediately)
        let launchSSH = library.readyAtLaunch()
        #if QOO_PAIRING
        log.trial(.launch)
        if launchSSH { log.trial(.automaticSSH) }
        pairing.progress = log.trial
        host.progress = log.trial
        if !launchSSH {
            guide.recheck()
            pairing.show()
        } else { guide.start() }
        #else
        guide.start()
        #endif
        if launchSSH { host.start(apps: library) }
        update()
    }

    @objc private nonisolated func unavailable(_ note: Notification) {
        // Also stop a listener between viewers, when there is no Server.
        Task { @MainActor in
            #if QOO_PAIRING
            self.pairing.close()
            #endif
            self.host.stopListener()
        }
    }

    private func rebuild() {
        let launch = library.launchMenu
        onLaunch.title = launch.title
        #if QOO_PAIRING
        onLaunch.title += " · SSH"
        #endif
        onLaunch.toolTip = launch.details
        choices.removeAllItems()
        choices.addItem(withTitle: "Add Apps…", action: #selector(addApps), keyEquivalent: "").target = self
        if !library.choices.isEmpty { choices.addItem(.separator()) }
        for (index, choice) in library.choices.enumerated() {
            let name = Sharing.label(choice.app.name)
            let row = choices.addItem(withTitle: "\(name)  ·  \(Sharing.label(choice.app.bundle))",
                                      action: #selector(toggle(_:)), keyEquivalent: "")
            row.target = self
            row.tag = index
            row.state = choice.enabled ? .on : .off
            row.toolTip = choice.app.path
        }
        if library.choices.contains(where: { !$0.enabled }) {
            choices.addItem(.separator())
            choices.addItem(withTitle: "Forget Unchecked Apps", action: #selector(forget), keyEquivalent: "").target = self
        }
        choose.title = "Apps · \(library.choices.filter(\.enabled).count) checked"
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
            let answer = alert.runModal()
            guard answer == .alertFirstButtonReturn || answer == .alertSecondButtonReturn else { return }
            for app in selected { library.add(app, enabled: answer == .alertFirstButtonReturn) }
        }
        rebuild()
        host.appsChanged()
        if missed { explain("Some apps could not be verified", "Choose signed applications other than this host.") }
    }

    private func explain(_ title: String, _ message: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.runModal()
    }

    @objc private func forget() {
        library.forgetUnchecked()
        rebuild()
    }

    @objc private func toggle(_ item: NSMenuItem) {
        guard library.choices.indices.contains(item.tag) else { return }
        let choice = library.choices[item.tag]
        if !choice.enabled {
            library.watch?.mark(.signature)
            guard choice.app.matches() else {
                explain("App unavailable", "Select this app again if it moved or its signature changed.")
                return
            }
            if host.sharingApps && !confirm([choice.app]) { return }
        }
        library.toggle(item.tag)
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
        alert.addButton(withTitle: "Allow")
        alert.addButton(withTitle: "Cancel")
        return alert.runModal() == .alertFirstButtonReturn
    }

    private func confirmApps(site: String? = nil) -> Bool {
        let apps = library.allowed
        guard !apps.isEmpty, apps.count == library.choices.filter(\.enabled).count else {
            explain("Check the app list", "Check at least one available app. Uncheck or replace apps that have moved or changed identity.")
            return false
        }
        return confirm(apps, site: site)
    }

    @objc private func beginApps() {
        if confirmApps() { host.start(apps: library) }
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
            guard alert.runModal() == .alertSecondButtonReturn else { return }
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
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        host.setKeepAwake(!host.keepAwake)
    }

    @objc private func checkTyping() { host.checkTyping() }
    @objc private func toggleInput() { host.setAllowInput(!host.allowInput) }
    @objc private func showGuide() { guide.show() }
    func menuWillOpen(_ menu: NSMenu) { guide.recheck(); update() }

    @objc private func begin() { host.start() }
    @objc private func end() { host.stop() }

    private func update() {
        let idle = host.phase == .idle
        let connected = [.preparing, .connected, .choosing, .sharing].contains(host.phase)
        let active = host.phase == .sharing || host.sharingApps
        let icon = active ? "rectangle.inset.filled.and.person.filled" : "macwindow"
        let button = item.button
        button?.image = NSImage(systemSymbolName: icon, accessibilityDescription: "Qoo Mac Host")
        button?.imagePosition = .imageLeading
        button?.title = active ? " Qoo · Sharing" : " Qoo"
        if host.phase == .preparing { button?.title = " Qoo · Sharing · Checking apps" }
        else if host.checkingTyping { button?.title = " Qoo · Sharing · Switch apps now" }
        else if host.typingReport != nil { button?.title = " Qoo · Sharing · Check ready" }
        check.isHidden = !host.sharingApps
        check.isEnabled = host.canCheckTyping && !host.checkingTyping
        check.toolTip = "Click another app within three seconds, then reopen this menu for the result."
        report.isHidden = host.typingReport == nil && !host.checkingTyping
        report.title = host.typingReport ?? "Click another app within three seconds and reopen this menu."
        button?.toolTip = "Qoo Mac Host — \(host.phase.rawValue)"
        let access = guide.report
        let trusted = access?.control == true
        let chosen = library.choices.contains(where: { $0.enabled })
        let status = host.inputStatus
        state.title = host.headline(chosen: chosen, access: access, status: status)
        permissions.title = access?.screen == false ? "Permissions…  ·  Check screen access" : "Permissions…"
        if access?.screen == true && !trusted && host.canEnableInput {
            permissions.title = "Permissions…  ·  Set up TextEdit input"
        }
        account.isHidden = !connected
        account.title = "Local account · \(NSUserName())"
        #if QOO_PAIRING
        paired.isEnabled = idle
        if !idle { pairing.close() }
        else if host.problem == nil { state.title = "Not sharing · Choose Pair or Share via qoo…" }
        if let origin = host.doorOrigin {
            account.isHidden = false
            account.title = "Sharing via " + origin
        }
        #endif
        viewer.isHidden = host.viewer == nil
        viewer.title = "Viewer reports · \(host.viewer ?? "")"
        input.isHidden = !host.sharingApps
        hint.isHidden = input.isHidden
        input.state = host.allowInput ? .on : .off
        input.isEnabled = host.allowInput || (host.canEnableInput && trusted)
        if host.catalogExpired { hint.title = "The Mac cannot check its shared apps. Retrying…" }
        else if !trusted { hint.title = "TextEdit only · Check Permissions…" }
        else if !host.canEnableInput { hint.title = "TextEdit only · Connect a viewer first" }
        else { hint.title = "Background TextEdit documents only · Resets on disconnect" }
        let scope = status == .allowed ? "TextEdit input enabled" : "Checked apps · View only"
        selection.title = host.sharingApps ? scope : (host.selection ?? "No window shared")
        selection.isHidden = idle
        error.isHidden = host.problem == nil
        error.title = host.problem ?? ""
        awake.state = host.keepAwake ? .on : .off
        onLaunch.state = library.shareOnLaunch ? .on : .off
        onLaunch.isEnabled = library.shareOnLaunch || library.choices.contains(where: { $0.enabled })
        startApps.isHidden = !idle
        startApps.isEnabled = chosen
        start.isHidden = !idle
        stop.isHidden = idle
        stop.isEnabled = host.phase != .stopping
        if idle && quitting { NSApp.reply(toApplicationShouldTerminate: true) }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        #if QOO_PAIRING
        pairing.close()
        #endif
        guard host.phase != .idle else { return .terminateNow }
        quitting = true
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
