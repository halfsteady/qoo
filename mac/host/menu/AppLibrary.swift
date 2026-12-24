import AppKit
import Security

// Pin both the selected path and the app's designated signing requirement.
// A bundle identifier alone can be shared by unrelated copies.
extension SharedApp {
    static func read(_ url: URL) -> SharedApp? {
        let url = url.resolvingSymlinksInPath()
        guard url.isFileURL, url.pathExtension.lowercased() == "app",
              let bundle = Bundle(url: url), let id = bundle.bundleIdentifier,
              !id.isEmpty, id.utf8.count <= 255, id != Bundle.main.bundleIdentifier,
              bundle.object(forInfoDictionaryKey: "CFBundlePackageType") as? String == "APPL"
        else { return nil }
        guard let requirement = signingRequirement(url) else { return nil }
        let name = bundle.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String
            ?? bundle.object(forInfoDictionaryKey: "CFBundleName") as? String
            ?? url.deletingPathExtension().lastPathComponent
        guard !name.isEmpty, name.utf8.count <= 1024 else { return nil }
        let result = SharedApp(bundle: id, name: name, path: url.path, requirement: requirement)
        return result.matches() ? result : nil
    }

    static func signingRequirement(_ url: URL) -> Data? {
        var code: SecStaticCode?
        var requirement: SecRequirement?
        var bytes: CFData?
        guard SecStaticCodeCreateWithPath(url as CFURL, [], &code) == errSecSuccess, let code,
              SecCodeCopyDesignatedRequirement(code, [], &requirement) == errSecSuccess, let requirement,
              SecRequirementCopyData(requirement, [], &bytes) == errSecSuccess, let bytes else { return nil }
        return bytes as Data
    }

    func matchesProcess(_ pid: pid_t) -> Bool {
        var guest: SecCode?
        var rule: SecRequirement?
        let attributes = [kSecGuestAttributePid as String: pid] as CFDictionary
        guard SecCodeCopyGuestWithAttributes(nil, attributes, [], &guest) == errSecSuccess, let guest,
              SecRequirementCreateWithData(requirement as CFData, [], &rule) == errSecSuccess, let rule
        else { return false }
        return SecCodeCheckValidity(guest, [], rule) == errSecSuccess
    }

    var url: URL { URL(fileURLWithPath: path) }

    func matches(full: Bool = false, checkExecutable: Bool = false) -> Bool {
        guard url.resolvingSymlinksInPath().path == path, Bundle(url: url)?.bundleIdentifier == bundle
        else { return false }
        var code: SecStaticCode?
        var rule: SecRequirement?
        let checks = checkExecutable ? kSecCSDoNotValidateResources : kSecCSBasicValidateOnly
        let flags = full ? SecCSFlags() : SecCSFlags(rawValue: checks)
        guard SecStaticCodeCreateWithPath(url as CFURL, [], &code) == errSecSuccess, let code,
              SecRequirementCreateWithData(requirement as CFData, [], &rule) == errSecSuccess, let rule
        else { return false }
        return SecStaticCodeCheckValidity(code, flags, rule) == errSecSuccess
    }
}

@MainActor final class AppLibrary: AppAccess {
    struct Choice: Codable {
        let app: SharedApp
        var enabled: Bool
    }

    var watch: ShareWatch?
    let history = WindowHistory(log: WindowLog().submit)
    var localCatalog: AppCatalog? { nil }
    func makeSource(capture: @escaping () -> Bool) -> (any WindowSource)? {
        MacWindows(library: self, capture: capture)
    }
    private let defaults: UserDefaults
    private let key = "LocalAppChoices"
    private let launchKey = "ShareOnLaunchApps"
    private(set) var choices: [Choice]
    private var icons = [SharedApp: Data]()

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        choices = defaults.data(forKey: key).flatMap { try? JSONDecoder().decode([Choice].self, from: $0) } ?? []
    }

    private var checked: [SharedApp] { choices.filter(\.enabled).map(\.app) }

    var launchMenu: (title: String, details: String?) {
        let apps = checked
        let names = apps.prefix(2).map { app in
            let name = Sharing.label(app.name)
            return name.count > 18 ? String(name.prefix(17)) + "…" : name
        }
        let summary: String
        switch apps.count {
        case 0: summary = "Checked Apps"
        case 1: summary = names[0]
        case 2: summary = names.joined(separator: " and ")
        default: summary = names.joined(separator: ", ") + " and \(apps.count - 2) More"
        }
        let details = apps.map { "\(Sharing.label($0.name)) · \(Sharing.label($0.bundle))" }
        return ("Automatically Share \(summary) on Launch", details.isEmpty ? nil : details.joined(separator: "\n"))
    }

    // Consent covers exactly the reviewed paths and signing requirements.
    // Missing or changed apps cannot silently narrow or expand this list.
    var shareOnLaunch: Bool {
        guard let data = defaults.data(forKey: launchKey),
              let approved = try? JSONDecoder().decode([SharedApp].self, from: data)
        else { return false }
        return !approved.isEmpty && approved == checked
    }

    func setLaunchApps(_ approved: [SharedApp]) {
        guard !approved.isEmpty, approved == checked else {
            defaults.removeObject(forKey: launchKey)
            return
        }
        defaults.set(try? JSONEncoder().encode(approved), forKey: launchKey)
    }

    func readyAtLaunch(verify: (SharedApp) -> Bool = { $0.matches() }) -> Bool {
        guard shareOnLaunch, checked.allSatisfy(verify) else {
            setLaunchApps([])
            return false
        }
        return true
    }

    private func save() {
        if !shareOnLaunch { setLaunchApps([]) }
        defaults.set(try? JSONEncoder().encode(choices), forKey: key)
    }

    func add(_ app: SharedApp, enabled: Bool = false) {
        choices.removeAll { choice in
            guard choice.app.bundle.caseInsensitiveCompare(app.bundle) == .orderedSame else { return false }
            history.forget(choice.app)
            return true
        }
        choices.append(Choice(app: app, enabled: enabled))
        icons.removeAll()
        save()
    }

    func toggle(_ index: Int) {
        guard choices.indices.contains(index) else { return }
        choices[index].enabled.toggle()
        if !choices[index].enabled { history.forget(choices[index].app) }
        save()
    }

    func forgetUnchecked() {
        choices.removeAll { !$0.enabled }
        icons.removeAll()
        save()
    }

    var allowed: [SharedApp] {
        watch?.mark(.signature)
        return choices.compactMap { $0.enabled && $0.app.matches() ? $0.app : nil }
    }

    func enabled(_ app: SharedApp) -> Bool {
        choices.contains { $0.enabled && $0.app == app }
    }

    // Isolate potentially slow security, Launch Services and privacy
    // checks. Bound calls that survive cancellation in a system API.
    private var lookups = 0
    func lookupCatalog() async -> AppCatalog? {
        guard lookups < 2 else { return nil }
        lookups += 1
        defer { lookups -= 1 }
        let choices = checked
        let started = ProcessInfo.processInfo.systemUptime
        let job = Task.detached(priority: .userInitiated) { [watch] in
            watch?.catalog(.capture)
            let capture = CGPreflightScreenCaptureAccess()
            watch?.catalog(.signature)
            let apps = choices.filter { !Task.isCancelled && $0.matches() }
            let running = Set(apps.filter { app in
                !Task.isCancelled && Self.instances(app).contains {
                    $0.bundleURL?.resolvingSymlinksInPath().path == app.path
                }
            })
            return AppCatalog(apps: apps, running: running, capture: capture, started: started)
        }
        let catalog = await withTaskCancellationHandler { await job.value } onCancel: { job.cancel() }
        guard !Task.isCancelled, checked == choices else { return nil }
        return catalog
    }

    private nonisolated static func instances(_ app: SharedApp) -> [NSRunningApplication] {
        NSRunningApplication.runningApplications(withBundleIdentifier: app.bundle).filter { !$0.isTerminated }
    }

    func validateForOpen(_ app: SharedApp) async -> Bool {
        return await Task.detached(priority: .userInitiated) {
            let running = Self.instances(app)
            guard running.allSatisfy({ $0.bundleURL?.resolvingSymlinksInPath().path == app.path }),
                  app.matches(full: running.isEmpty, checkExecutable: true) else { return false }
            let current = Self.instances(app)
            return (running.isEmpty || !current.isEmpty) &&
                current.allSatisfy { $0.bundleURL?.resolvingSymlinksInPath().path == app.path }
        }.value
    }

    func open(_ app: SharedApp, completion: @escaping @MainActor @Sendable (Bool) -> Void) {
        guard enabled(app) else { completion(false); return }
        watch?.mark(.open)
        let config = NSWorkspace.OpenConfiguration()
        config.activates = false
        config.addsToRecentItems = false
        config.promptsUserIfNeeded = false
        NSWorkspace.shared.openApplication(at: app.url, configuration: config) { running, error in
            let ok = error == nil && running?.bundleURL?.resolvingSymlinksInPath().path == app.path
            DispatchQueue.main.async { completion(ok) }
        }
    }

    func icon(_ app: SharedApp) -> Data {
        if let image = icons[app] { return image }
        watch?.mark(.icon)
        let icon = NSWorkspace.shared.icon(forFile: app.path)
        guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 128, pixelsHigh: 128,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
            let context = NSGraphicsContext(bitmapImageRep: bitmap) else { return Data() }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        icon.draw(in: NSRect(x: 0, y: 0, width: 128, height: 128), from: .zero, operation: .copy, fraction: 1)
        NSGraphicsContext.restoreGraphicsState()
        let data = bitmap.representation(using: .png, properties: [:]) ?? Data()
        icons[app] = data
        return data
    }
}
