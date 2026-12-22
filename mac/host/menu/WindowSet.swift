import Foundation

// An instance is the launch, not just the PID. Original CG window numbers
// are preferred on reconnect but never reused within a connection.
struct WindowOwner: Hashable {
    let app: UInt32
    let pid: Int32
    let launched: Date
}

struct ListedWindow {
    let number: UInt32
    let owner: WindowOwner
    var info: WindowInfo
    var role: UInt8 = 0
    var parent: UInt32 = 0
}

@MainActor protocol WindowStream: AnyObject {
    func checkTimeout()
    func stop()
}

@MainActor protocol WindowSource: AnyObject {
    var authorized: Bool { get }
    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Bool)
    func attach(_ window: ListedWindow, session: WindowSession,
                failed: @escaping () -> Void) throws -> any WindowStream
}

@MainActor final class WindowSet {
    private struct Entry {
        let id: UInt32
        let owner: WindowOwner
        let route: WindowRoute
        let session: WindowSession
        let stream: any WindowStream
    }

    private let peer: Connection
    private let source: any WindowSource
    private let available: () -> Bool
    private let discard: (UInt32, Bool) -> Bool
    // Only one packet can be partly written on the shared connection.
    // Keep its app association even if its window has since closed.
    private var tail: (id: UInt32, app: UInt32)?
    private var apps = [UInt32: SharedApp]()
    private var entries = [UInt32: Entry]()
    private var instances = [WindowOwner: UInt32]()
    private var used = Set<UInt32>()
    private var next: UInt32 = .max
    private var revision = 0
    private var listing: Task<Void, Never>?
    private var stopped = false
    private var omitted = false
    private var failed = false
    private var permission: Bool?
    var canCapture: Bool { permission == true }
    private var scale: CGFloat = 1

    init(peer: Connection, source: any WindowSource, available: @escaping () -> Bool,
         discard: @escaping (UInt32, Bool) -> Bool) {
        self.peer = peer
        self.source = source
        self.available = available
        self.discard = discard
    }

    func begin(scale: CGFloat) throws {
        self.scale = scale
        try permissionChanged()
    }

    private func permissionChanged() throws {
        let authorized = source.authorized
        guard permission != authorized else { return }
        permission = authorized
        revision += 1
        listing?.cancel()
        if !authorized { try removeAll() }
        try peer.send(.status(authorized, .viewOnly, 0, false))
    }

    func set(_ id: UInt32, _ app: SharedApp, shown: Bool) throws {
        revision += 1
        listing?.cancel()
        if shown {
            apps[id] = app
        } else {
            apps.removeValue(forKey: id)
            try removeAll(app: id)
        }
    }

    func receive(_ id: UInt32, _ message: Viewer) throws {
        guard let entry = entries.values.first(where: { $0.id == id }), !entry.session.ended else { return }
        if case .live(false) = message { _ = discard(id, false) }
        try entry.session.receive(id: id, message: message)
    }

    func stop() {
        stopped = true
        revision += 1
        listing?.cancel()
        for entry in entries.values {
            entry.session.retire()
            entry.stream.stop()
        }
        entries.removeAll()
        apps.removeAll()
    }

    private func dropPictures(_ id: UInt32, app: UInt32, revoked: Bool = false) {
        if discard(id, revoked) { tail = (id, app) }
    }

    private func remove(_ number: UInt32, revoked: Bool = false) throws {
        guard let entry = entries.removeValue(forKey: number) else { return }
        let active = !entry.session.ended
        entry.session.retire()
        entry.stream.stop()
        dropPictures(entry.id, app: entry.owner.app, revoked: revoked)
        if active { try peer.send(.windowGone, id: entry.id) }
    }

    private func removeAll(app: UInt32? = nil) throws {
        if let tail, app == nil || tail.app == app {
            self.tail = nil
            _ = discard(tail.id, true)
        }
        try removeEntries(revoked: true) { app == nil || $0.value.owner.app == app }
    }

    private func removeEntries(revoked: Bool = false, where matches: ((key: UInt32, value: Entry)) -> Bool) throws {
        let removing = entries.filter(matches)
        for (number, _) in removing.sorted(by: { $0.value.route.parent > $1.value.route.parent }) {
            try remove(number, revoked: revoked)
        }
    }

    func tick() throws {
        guard !stopped, !peer.ended else { return }
        try permissionChanged()
        guard permission == true, !apps.isEmpty else { return }
        for entry in entries.values { entry.stream.checkTimeout() }
        guard listing == nil else { return }
        let token = revision
        listing = Task { [weak self, source, apps] in
            let result: (windows: [ListedWindow], omitted: Bool)?
            do { result = try await source.list(apps) }
            catch { result = nil }
            guard let self else { return }
            defer { self.listing = nil }
            guard !self.stopped, !self.peer.ended, token == self.revision, self.available() else { return }
            do {
                try self.permissionChanged()
                guard self.permission == true else { return }
                guard let result else {
                    try self.removeAll()
                    if !self.failed { try self.peer.send(.notice(2, "Cannot enumerate Mac windows")) }
                    self.failed = true
                    return
                }
                self.failed = false
                try self.apply(result.windows, omitted: result.omitted)
            } catch { _ = try? self.peer.send(.bye(3, "Cannot update Mac windows")) }
        }
    }

    private func allocate(_ preferred: UInt32) throws -> UInt32 {
        if preferred != 0 && used.insert(preferred).inserted { return preferred }
        while next != 0 {
            let candidate = next
            next -= 1
            if used.insert(candidate).inserted { return candidate }
        }
        throw HostError.invalidMessage
    }

    private func streamFailed(_ number: UInt32, id: UInt32) {
        guard let entry = entries[number], entry.id == id, !entry.session.ended else { return }
        entry.session.retire()
        entry.stream.stop()
        dropPictures(id, app: entry.owner.app)
        _ = try? peer.send(.windowGone, id: id)
        _ = try? peer.send(.notice(2, "A Mac window could not be streamed. Show the app again to retry."))
    }

    // Parents precede their direct children. An unresolved or cross-process
    // parent is never guessed. Keep retired entries until the window goes.
    private func apply(_ rows: [ListedWindow], omitted: Bool) throws {
        var missed = omitted
        let candidates = rows.filter { apps[$0.owner.app] != nil && $0.info.valid && $0.number != 0 }
        let numbers = Set(candidates.map(\.number))
        let roots = Set(candidates.filter { $0.parent == 0 }.map(\.number))
        try removeEntries { !numbers.contains($0.key) }
        for row in candidates.sorted(by: { $0.parent < $1.parent }) {
            guard !stopped, !peer.ended else { return }
            var parent: UInt32 = 0
            if row.parent != 0 {
                guard roots.contains(row.parent), let base = entries[row.parent], base.owner == row.owner,
                      !base.session.ended, base.route.parent == 0 else {
                    try remove(row.number)
                    missed = true
                    continue
                }
                parent = base.id
            }
            if instances[row.owner] == nil {
                guard instances.count < Int(UInt32.max) else { throw HostError.invalidMessage }
                instances[row.owner] = UInt32(instances.count + 1)
            }
            guard let instance = instances[row.owner] else { throw HostError.invalidMessage }
            let route = WindowRoute(app: row.owner.app, instance: instance, parent: parent, role: row.role)
            if let entry = entries[row.number], route == entry.route {
                try entry.session.update(row.info)
                continue
            }
            try remove(row.number)
            guard !stopped, !peer.ended else { return }
            let id = try allocate(row.number)
            let session = WindowSession(peer: peer, id: id, route: route, scale: scale)
            session.mayPublish = { [weak self] in
                guard let self else { return false }
                return self.apps[row.owner.app] != nil && self.available() && self.permission == true
            }
            let stream: any WindowStream
            do {
                stream = try source.attach(row, session: session) { [weak self] in
                    self?.streamFailed(row.number, id: id)
                }
            } catch {
                used.remove(id)
                missed = true
                continue
            }
            session.onEnd = { [weak self, weak stream] in
                stream?.stop()
                self?.dropPictures(id, app: row.owner.app)
            }
            entries[row.number] = Entry(id: id, owner: row.owner, route: route, session: session, stream: stream)
            try session.update(row.info)
        }
        if missed && !self.omitted {
            try peer.send(.notice(1, "Some windows could not be identified. Use them on the Mac."))
        }
        self.omitted = missed
    }
}
