import Foundation

// The path and code requirement stay on the Mac. A number from a viewer
// can only address an entry already announced to that connection.
struct SharedApp: Codable, Hashable, Sendable {
    let bundle: String
    let name: String
    let path: String
    let requirement: Data
}

struct AppCatalog: Sendable {
    let apps: [SharedApp]
    let running: Set<SharedApp>
    let capture: Bool
    var started = ProcessInfo.processInfo.systemUptime
    func fresh(at now: TimeInterval) -> Bool { now - started < 3 }
}

// Only local choices and a recent, complete verification may authorize
// a viewer. A hung call cannot keep a previous decision alive.
@MainActor final class CatalogCache {
    private(set) var snapshot: AppCatalog
    private let now: () -> TimeInterval

    init(_ initial: AppCatalog, now: @escaping () -> TimeInterval) {
        snapshot = initial
        self.now = now
    }

    enum State { case fresh, held, expired }
    var state: State {
        let time = now()
        if snapshot.fresh(at: time) { return .fresh }
        return time - snapshot.started < 10 ? .held : .expired
    }

    func accept(_ next: AppCatalog) {
        guard next.started >= snapshot.started, next.fresh(at: now()) else { return }
        snapshot = next
    }
}

@MainActor protocol AppAccess: AnyObject {
    func lookupCatalog() async -> AppCatalog?
    var localCatalog: AppCatalog? { get }
    var history: WindowHistory { get }
    var watch: ShareWatch? { get set }
    func makeSource(capture: @escaping () -> Bool) -> (any WindowSource)?
    func enabled(_ app: SharedApp) -> Bool
    func icon(_ app: SharedApp) -> Data
    func validateForOpen(_ app: SharedApp) async -> Bool
    func open(_ app: SharedApp, completion: @escaping @MainActor @Sendable (Bool) -> Void)
}

@MainActor final class AppSession: DesktopSession {
    let peer: Connection
    private let apps: any AppAccess
    private let windows: WindowSet?
    private let available: () -> Bool
    private var greeted = false
    private let cache: CatalogCache?
    private let now: () -> TimeInterval
    private var checking: Task<Void, Never>?
    private var nextCheck: TimeInterval = 0

    private var state = CatalogCache.State.fresh
    private let setExpired: (Bool) -> Void

    private var catalog: AppCatalog? {
        guard let cache else { return apps.localCatalog }
        return cache.state == .fresh ? cache.snapshot : nil
    }

    private func permits(_ app: SharedApp) -> Bool {
        apps.enabled(app) && catalog?.apps.contains(app) == true
    }
    private(set) var lastPing = ProcessInfo.processInfo.systemUptime
    private var nextID: UInt32 = 0
    private var known = [UInt32: SharedApp]()
    private var running = Set<UInt32>()
    private var all = false
    private(set) var shown = Set<UInt32>()
    private var opening = Set<UInt32>()
    private var lastOpen = [UInt32: TimeInterval]()

    init(apps: any AppAccess, available: @escaping () -> Bool,
         initial: AppCatalog? = nil,
         now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
         setExpired: @escaping (Bool) -> Void = { _ in },
         discard: @escaping (UInt32, Bool) -> Bool = { _, _ in false },
         inputStatus: @escaping () -> InputStatus = { .viewOnly }, driver: any DocumentDriver = TextEditDriver(),
         output: @escaping (Data) throws -> Void) throws {
        self.apps = apps
        self.available = available
        self.now = now
        self.setExpired = setExpired
        let cache = initial.map { CatalogCache($0, now: now) }
        self.cache = cache
        nextCheck = now() + 1
        let connection = try Connection(helloSent: initial != nil, output: output)
        peer = connection
        let source = apps.makeSource { cache?.snapshot.capture ?? false }
        windows = source.map { WindowSet(peer: connection, source: $0, history: apps.history,
                                         available: available, now: now, discard: discard,
                                         inputStatus: inputStatus, driver: driver,
                                         current: { (cache?.state ?? .fresh) == .fresh },
                                         permitted: { app in
                                             guard apps.enabled(app) else { return false }
                                             guard let cache else { return true }
                                             return cache.state == .fresh && cache.snapshot.capture &&
                                                 cache.snapshot.apps.contains(app)
                                         }) }
    }

    #if QOO_FOREGROUND
    // Local consent and observations only. Never called by a viewer message.
    func setForeground(_ port: (any ForegroundPort)?) throws {
        try windows?.setForeground(port)
    }

    func interruptForeground(_ reason: WindowTurn.Block) {
        windows?.interruptForeground(reason)
    }
    #endif

    private func show(_ id: UInt32, _ on: Bool) throws {
        guard let app = known[id] else { return }
        if shown.contains(id) == on {
            if on { windows?.retry(id) }
            return
        }
        if on { shown.insert(id) }
        else { shown.remove(id) }
        try windows?.set(id, app, shown: on)
    }

    func refresh() throws {
        guard greeted, !peer.ended else { return }
        let previous = state
        state = cache?.state ?? .fresh
        if state != .fresh && previous == .fresh { windows?.hold() }
        if state == .expired && previous != .expired {
            setExpired(true)
            try notice("The Mac cannot check its shared apps.")
        } else if state == .fresh && previous == .expired {
            setExpired(false)
        }
        if state == .fresh { try windows?.refreshPermissions() }
        // Use one age decision for the whole update. Crossing three
        // seconds during a status check must not empty the app list.
        let current = cache?.snapshot ?? apps.localCatalog
        let selected: [SharedApp]
        switch state {
        case .fresh: selected = current?.apps.filter(apps.enabled) ?? []
        case .held: selected = known.values.filter(apps.enabled)
        case .expired: selected = []
        }
        for id in known.keys.sorted() {
            guard let app = known[id], !selected.contains(app) else { continue }
            try show(id, false)
            known.removeValue(forKey: id)
            running.remove(id)
            opening.remove(id)
            lastOpen.removeValue(forKey: id)
            try peer.send(.appGone, id: id)
        }
        guard state == .fresh else { return }
        if previous != .fresh { try windows?.resume() }
        for app in selected {
            let old = known.first { $0.value == app }?.key
            if old == nil {
                guard nextID < UInt32.max else { throw HostError.invalidMessage }
                nextID += 1
                known[nextID] = app
            }
            let id = old ?? nextID
            let live = current?.running.contains(app) == true
            if old == nil || live != running.contains(id) {
                if live { running.insert(id) } else { running.remove(id) }
                try peer.send(.app(app.bundle, app.name, live), id: id)
                if old == nil && all { try show(id, true) }
            }
        }
    }

    private func notice(_ text: String) throws { try peer.send(.notice(1, text)) }

    private func requestOpen(_ id: UInt32, _ app: SharedApp) {
        let now = ProcessInfo.processInfo.systemUptime
        guard !opening.contains(id), now - (lastOpen[id] ?? -.infinity) >= 0.5 else { return }
        lastOpen[id] = now
        opening.insert(id)
        Task { [weak self, apps] in
            let progress = Task { [weak self] in
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
                guard let self, !self.peer.ended, self.opening.contains(id),
                      self.shown.contains(id), self.permits(app), self.available() else { return }
                try? self.notice("Checking \(app.name) before opening it")
            }
            let valid = await apps.validateForOpen(app)
            progress.cancel()
            guard let self, !self.peer.ended, self.known[id] == app else { return }
            // Recheck local consent after the asynchronous signature check.
            guard valid, self.shown.contains(id), self.permits(app), self.available() else {
                self.opened(id, ok: false)
                return
            }
            apps.open(app) { [weak self] ok in self?.opened(id, ok: ok) }
        }
    }

    private func opened(_ id: UInt32, ok: Bool) {
        guard !peer.ended, opening.remove(id) != nil else { return }
        if !ok { try? notice("Cannot open this application on the Mac") }
    }

    func receive(id: UInt32, message: Viewer) throws {
        if greeted, let cache, state != cache.state { try refresh() }
        if state != .fresh {
            switch message {
            case .button(_, let seq, _, _, _), .scroll(_, let seq, _, _, _, _, _),
                 .key(_, let seq, _, _, _, _, _, _):
                try peer.send(.result(seq, InputOutcome.dropped.rawValue), id: id)
                return
            case .open:
                if state == .held { try notice("The Mac is still checking its shared apps. Try again.") }
                return
            case .icon: try peer.send(.icon(Data()), id: id); return
            case .show(false) where id != 0: return try show(id, false)
            case .show(true) where id != 0: return
            case .motion: return
            default: break
            }
        }
        switch message {
        case .hello(_, _, _, _, let scale, let codecs):
            guard codecs.contains(1) else { return try end("H.264 required", code: 2) }
            greeted = true
            if let windows { try windows.begin(scale: CGFloat(scale), capture: cache?.snapshot.capture) }
            else { try peer.send(.status(false, .viewOnly, 0, false)) }
            try refresh()
        case .ping(let token):
            lastPing = ProcessInfo.processInfo.systemUptime
            try peer.send(.pong(token))
        case .show(let on) where id == 0:
            all = on
            try refresh()
            for key in known.keys.sorted() { try show(key, on) }
        case .show, .open, .icon:
            guard let app = known[id], permits(app) else {
                if case .icon = message { try peer.send(.icon(Data()), id: id) }
                else { try notice("This application is not shared on the Mac") }
                return
            }
            switch message {
            case .show(let on): try show(id, on)
            case .open:
                try show(id, true)
                requestOpen(id, app)
            case .icon:
                let png = apps.icon(app)
                try peer.send(.icon(png.count <= 1_048_576 ? png : Data()), id: id)
            default: break
            }
        case .button(_, let seq, _, _, _), .scroll(_, let seq, _, _, _, _, _),
             .key(_, let seq, _, _, _, _, _, _):
            if let windows { try windows.receive(id, message) }
            else { try peer.send(.result(seq, 3), id: id) }
        default: try windows?.receive(id, message)
        }
    }

    func tick() throws {
        guard greeted, !peer.ended else { return }
        if let cache {
            if state != cache.state { try refresh() }
            if now() >= nextCheck && checking == nil {
                nextCheck = now() + 1
                checking = Task { [weak self, apps] in
                    let result = await apps.lookupCatalog()
                    guard let self, !Task.isCancelled, !self.peer.ended else { return }
                    self.checking = nil
                    guard self.available() else { return }
                    do {
                        // An encode may have been suppressed before the timer
                        // saw the hold. Observe it before replacing the snapshot.
                        if self.state != cache.state { try self.refresh() }
                        if let result { cache.accept(result) }
                        try self.refresh()
                    } catch { self.peer.disconnect() }
                }
            }
        }
        if state == .fresh { try windows?.tick() }
    }

    func shutdown() {
        checking?.cancel()
        checking = nil
        windows?.stop()
    }

    func end(_ reason: String, code: UInt8?) throws {
        guard !peer.ended else { return }
        shutdown()
        try peer.send(.bye(code ?? (reason.isEmpty ? 0 : 3), reason))
    }

    func restrictSharing(_ state: ScreenState) throws {
        shutdown()
        if greeted { try peer.send(.status(windows?.canCapture ?? false, .viewOnly, state == .locked ? 1 : 2, false)) }
        try peer.send(.bye(3, "The Mac session is unavailable. Restart sharing on the Mac."))
    }
}
