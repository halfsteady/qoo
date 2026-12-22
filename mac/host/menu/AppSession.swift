import Foundation

// The path and code requirement stay on the Mac. A number from a viewer
// can only address an entry already announced to that connection.
struct SharedApp: Codable, Hashable, Sendable {
    let bundle: String
    let name: String
    let path: String
    let requirement: Data
}

@MainActor protocol AppAccess: AnyObject {
    var allowed: [SharedApp] { get }
    func permits(_ app: SharedApp) -> Bool
    func running(_ app: SharedApp) -> Bool
    func icon(_ app: SharedApp) -> Data
    func validateForOpen(_ app: SharedApp) async -> Bool
    func open(_ app: SharedApp, completion: @escaping @MainActor @Sendable (Bool) -> Void)
}

@MainActor final class AppSession: DesktopSession {
    let peer: Connection
    private let apps: any AppAccess
    private let available: () -> Bool
    private var greeted = false
    private(set) var lastPing = ProcessInfo.processInfo.systemUptime
    private var nextID: UInt32 = 0
    private var known = [UInt32: SharedApp]()
    private var running = Set<UInt32>()
    private var all = false
    private(set) var shown = Set<UInt32>()
    private var opening = Set<UInt32>()
    private var lastOpen = [UInt32: TimeInterval]()
    // Window publication plugs in here. Revoke windows before APP_GONE.
    var visibility: ((UInt32, SharedApp, Bool) throws -> Void)?

    init(apps: any AppAccess, available: @escaping () -> Bool,
         output: @escaping (Data) throws -> Void) throws {
        self.apps = apps
        self.available = available
        peer = try Connection(output: output)
    }

    private func show(_ id: UInt32, _ on: Bool) throws {
        guard let app = known[id], shown.contains(id) != on else { return }
        if on { shown.insert(id) }
        else { shown.remove(id) }
        try visibility?(id, app, on)
    }

    func refresh() throws {
        guard greeted, !peer.ended else { return }
        let selected = apps.allowed
        for id in known.keys.sorted() {
            guard let app = known[id], !selected.contains(app) else { continue }
            try show(id, false)
            known.removeValue(forKey: id)
            running.remove(id)
            opening.remove(id)
            lastOpen.removeValue(forKey: id)
            try peer.send(.appGone, id: id)
        }
        for app in selected {
            let old = known.first { $0.value == app }?.key
            if old == nil {
                guard nextID < UInt32.max else { throw HostError.invalidMessage }
                nextID += 1
                known[nextID] = app
            }
            let id = old ?? nextID
            let live = apps.running(app)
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
            let valid = await apps.validateForOpen(app)
            guard let self, !self.peer.ended, self.known[id] == app else { return }
            // Recheck local consent after the asynchronous signature check.
            guard valid, self.shown.contains(id), apps.permits(app), self.available() else {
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
        switch message {
        case .hello(_, _, _, _, _, let codecs):
            guard codecs.contains(1) else { return try end("H.264 required", code: 2) }
            greeted = true
            // App selection and launch only until multi-window capture is available.
            try peer.send(.status(false, .viewOnly, 0, false))
            try refresh()
        case .ping(let token):
            lastPing = ProcessInfo.processInfo.systemUptime
            try peer.send(.pong(token))
        case .show(let on) where id == 0:
            all = on
            try refresh()
            for key in known.keys.sorted() { try show(key, on) }
        case .show, .open, .icon:
            guard let app = known[id], apps.permits(app) else {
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
            try peer.send(.result(seq, 3), id: id)
        default: break
        }
    }

    func end(_ reason: String, code: UInt8?) throws {
        guard !peer.ended else { return }
        for id in shown.sorted() { try show(id, false) }
        try peer.send(.bye(code ?? (reason.isEmpty ? 0 : 3), reason))
    }

    func restrictSharing(_ state: ScreenState) throws {
        if state == .locked && greeted { try peer.send(.status(false, .viewOnly, 1, false)) }
        try peer.send(.bye(3, "The Mac session is unavailable. Restart sharing on the Mac."))
    }
}
