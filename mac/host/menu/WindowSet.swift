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
    var visible = true
    var layer = 0
    var onScreen: Bool?
    enum Exclusion: String { case layer, ambiguous, invalid }
    var excluded: Exclusion?
    var role: UInt8 = 0
    var parent: UInt32 = 0
    // Local evidence only. Sharing mode never decides eligibility.
    enum Sharing: String { case unknown, none, readOnly, readWrite }
    var sharing: Sharing = .unknown
    var ax: WindowEvidence.Kind = .unavailable
}

@MainActor protocol WindowStream: AnyObject {
    func checkTimeout()
    func stop()
}

@MainActor protocol WindowSource: AnyObject {
    var authorized: Bool { get }
    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Set<UInt32>)
    func verifyAttachments(_ candidates: Set<WindowOwner>) async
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
    private let history: WindowHistory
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
    private var warned = Set<SharedApp>()
    private var retrying = Set<UInt32>()
    private var pendingFailures = Set<UInt32>()
    private let now: () -> TimeInterval
    private var started: TimeInterval = 0
    private var failingSince: TimeInterval?
    private var expired = false
    private let grace: TimeInterval = 5
    private var permission: Bool?
    private let current: () -> Bool
    private let permitted: (SharedApp) -> Bool
    private let inputStatus: () -> InputStatus
    private var lastStatus: InputStatus?
    private var input: InputQueue?
    var canCapture: Bool { permission == true }
    private var scale: CGFloat = 1

    init(peer: Connection, source: any WindowSource, history: WindowHistory, available: @escaping () -> Bool,
         now: @escaping () -> TimeInterval, discard: @escaping (UInt32, Bool) -> Bool,
         inputStatus: @escaping () -> InputStatus = { .viewOnly }, driver: any DocumentDriver = TextEditDriver(),
         current: @escaping () -> Bool = { true },
         permitted: @escaping (SharedApp) -> Bool = { _ in true }) {
        self.current = current
        self.permitted = permitted
        self.peer = peer
        self.source = source
        self.history = history
        self.available = available
        self.now = now
        self.discard = discard
        self.inputStatus = inputStatus
        input = InputQueue(driver: driver, history: history, now: now, target: { [weak self] id in
            self?.inputWindow(id)
        }, notify: { [weak peer] id, notice in
            guard let peer, !peer.ended else { return }
            do { try peer.send(.notice(1, notice.rawValue), id: id) }
            catch { peer.disconnect() }
        }, caret: { [weak peer] window, box in
            guard let peer, !peer.ended else { return }
            let r = box ?? .zero
            do {
                try peer.send(.caret(Float(r.minX), Float(r.minY), Float(r.height), window.geometry), id: window.id)
            } catch { peer.disconnect() }
        }, reply: { [weak peer] id, sequence, result in
            guard let peer, !peer.ended else { return }
            do { try peer.send(.result(sequence, result.rawValue), id: id) }
            catch { peer.disconnect() }
        })
    }

    #if QOO_FOREGROUND
    private var lastFront = false

    func setForeground(_ port: (any ForegroundPort)?) throws {
        input?.interruptForeground(.stop)
        input?.foreground.setLocally(lastStatus == .allowed ? port : nil)
        try refreshInput(force: true)
    }

    func interruptForeground(_ reason: WindowTurn.Block) {
        input?.interruptForeground(reason)
    }
    #endif

    private func inputWindow(_ id: UInt32) -> InputWindow? {
        guard !stopped, !peer.ended, permission == true, source.authorized, available(), inputStatus() == .allowed,
              let (number, entry) = entries.first(where: { $0.value.id == id }),
              !entry.session.ended,
              let size = entry.session.points, entry.session.pixels != nil,
              let app = apps[entry.owner.app], permitted(app) else { return nil }
        let root = entry.route.parent == 0 && entry.route.role == 0
        #if QOO_FOREGROUND
        if !InputWindow.eligible(app), input?.foreground.permits(app) == true {
            var window = InputWindow(id: id, number: number, owner: entry.owner, app: app,
                                     size: size, geometry: entry.session.geometry)
            if !root {
                guard [2, 3].contains(entry.route.role), entry.route.parent != 0,
                      let parent = entries.values.first(where: { $0.id == entry.route.parent }),
                      parent.owner == entry.owner, parent.route.parent == 0, parent.route.role == 0,
                      !parent.session.ended, parent.session.pixels != nil else { return nil }
                window.popupParent = parent.id
            }
            return window
        }
        #endif
        guard root, InputWindow.eligible(app) else { return nil }
        return InputWindow(id: id, number: number, owner: entry.owner, app: app, size: size, geometry: entry.session.geometry)
    }

    func begin(scale: CGFloat, capture: Bool? = nil) throws {
        self.scale = scale
        try refreshPermissions(capture)
    }

    private func invalidateScan() {
        revision += 1
        listing?.cancel()
        listing = nil
    }

    func hold() {
        invalidateScan()
        failingSince = nil
        expired = false
        for entry in entries.values { entry.session.hold() }
        input?.cancel()
    }

    func resume() throws {
        for entry in entries.values { try entry.session.resume() }
    }

    func refreshPermissions(_ initial: Bool? = nil) throws {
        guard initial != nil || current() else { return }
        let authorized = initial ?? source.authorized
        let changed = permission != authorized
        if changed {
            permission = authorized
            invalidateScan()
            failingSince = nil
            expired = false
            if !authorized { try removeAll() }
        }
        try refreshInput(force: changed)
    }

    func refreshInput(force: Bool = false) throws {
        let status = permission == true && available() ? inputStatus() : .viewOnly
        #if QOO_FOREGROUND
        let front = status == .allowed && input?.foreground.enabled == true
        guard force || status != lastStatus || front != lastFront else { return }
        lastFront = front
        if status != .allowed { input?.interruptForeground(.permissionLost) }
        #else
        let front = false
        guard force || status != lastStatus else { return }
        #endif
        if status != .allowed { input?.cancel() }
        lastStatus = status
        try peer.send(.status(permission == true, status, 0, front))
    }

    func set(_ id: UInt32, _ app: SharedApp, shown: Bool) throws {
        invalidateScan()
        if shown {
            apps[id] = app
        } else {
            apps.removeValue(forKey: id)
            try removeAll(app: id)
        }
    }

    // Retry only windows already retired at the time of this request.
    // Active streams keep their credit, layout and wire identity.
    func retry(_ app: UInt32) {
        for entry in entries.values where entry.owner.app == app && entry.session.ended {
            retrying.insert(entry.id)
        }
    }

    func receive(_ id: UInt32, _ message: Viewer) throws {
        switch message {
        case .key, .focus, .leave, .scroll, .motion, .button:
            try refreshPermissions()
            if lastStatus != .allowed, case .button(_, let seq, _, _, _) = message {
                try peer.send(.result(seq, 3), id: id)
                return
            }
            input?.receive(id, message)
            return
        default: break
        }
        guard let entry = entries.values.first(where: { $0.id == id }), !entry.session.ended else { return }
        if case .live(false) = message { input?.cancel(id); _ = discard(id, false) }
        try entry.session.receive(id: id, message: message)
    }

    func stop() {
        stopped = true
        #if QOO_FOREGROUND
        input?.interruptForeground(.disconnect)
        #endif
        input?.cancel()
        invalidateScan()
        for entry in entries.values {
            entry.session.retire()
            entry.stream.stop()
        }
        entries.removeAll()
        pendingFailures.removeAll()
        apps.removeAll()
    }

    private func dropPictures(_ id: UInt32, app: UInt32, revoked: Bool = false) {
        if discard(id, revoked) { tail = (id, app) }
    }

    private func remove(_ number: UInt32, revoked: Bool = false) throws {
        guard let entry = entries.removeValue(forKey: number) else { return }
        input?.gone(entry.id)
        retrying.remove(entry.id)
        pendingFailures.remove(entry.id)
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

    private func scanFailed(since start: TimeInterval) throws {
        if failingSince == nil {
            failingSince = start
            try peer.send(.notice(2, "Cannot update Mac windows. Retrying."))
        }
        if let since = failingSince, !expired, now() - since >= grace {
            expired = true
            try removeAll()
        }
    }

    func tick() throws {
        guard !stopped, !peer.ended else { return }
        input?.tick()
        try refreshPermissions()
        guard current(), permission == true, !apps.isEmpty else { return }
        for entry in entries.values { entry.stream.checkTimeout() }
        // Cancellation alone cannot make an unresponsive framework return.
        // Retire the token so a late callback cannot replace a newer scan.
        if listing != nil && now() - started >= grace {
            history.timedOut(after: now() - started)
            invalidateScan()
            try scanFailed(since: started)
        } else if let since = failingSince, !expired, now() - since >= grace {
            try scanFailed(since: since)
        }
        guard listing == nil, !stopped, !peer.ended else { return }
        guard history.reserve() else {
            // Even a fresh connection may be waiting for two cancelled
            // framework calls. Apply the same grace period while blocked.
            try scanFailed(since: now())
            return
        }
        let token = revision
        started = now()
        // A lookup already in flight when a stream ends may still list a
        // closed window. Only confirm failures known before this lookup.
        let confirming = pendingFailures
        listing = Task { [weak self, source, apps, history, now, started] in
            let result: (windows: [ListedWindow], omitted: Set<UInt32>)?
            do {
                try Task.checkCancellation()
                let inventory = try await source.list(apps)
                try Task.checkCancellation()
                if let candidates = self?.attachments(inventory.windows) {
                    await source.verifyAttachments(candidates)
                }
                try Task.checkCancellation()
                result = inventory
            } catch { result = nil }
            history.returned(after: now() - started, cancelled: Task.isCancelled)
            guard let self, token == self.revision else { return }
            self.listing = nil
            guard !self.stopped, !self.peer.ended, self.available(), self.current() else { return }
            do {
                try self.refreshPermissions()
                guard self.permission == true else { return }
                guard let result, self.now() - self.started < self.grace else {
                    try self.scanFailed(since: self.started)
                    return
                }
                self.failingSince = nil
                self.expired = false
                try self.apply(result.windows, omitted: result.omitted, confirming: confirming)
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
        input?.gone(id)
        entry.session.retire()
        entry.stream.stop()
        dropPictures(id, app: entry.owner.app)
        // ScreenCaptureKit can stop before we learn of a normal close.
        // Retire immediately, then check the unique wire id on a fresh scan.
        pendingFailures.insert(id)
        _ = try? peer.send(.windowGone, id: id)
    }

    private func eligible(_ row: ListedWindow) -> Bool {
        guard let app = apps[row.owner.app], row.excluded == nil, row.number != 0,
              row.info.valid, !history.shouldHold(row, app: app) else { return false }
        return row.visible || history.seen(row, app: app)
    }

    // Recheck only owners that might acquire a new stream. A retained
    // sheet follows its parent's wire id, including a retry of the parent.
    private func attachments(_ rows: [ListedWindow]) -> Set<WindowOwner> {
        guard current() else { return [] }
        let candidates = rows.filter(eligible)
        let roots = candidates.filter { $0.parent == 0 }
        func retained(_ row: ListedWindow, parent: UInt32) -> Entry? {
            guard let old = entries[row.number], old.owner == row.owner, old.route.role == row.role,
                  old.route.parent == parent, !retrying.contains(old.id) else { return nil }
            return old
        }
        var owners = Set<WindowOwner>()
        var parents = [UInt32: Entry]()
        for root in roots {
            if let old = retained(root, parent: 0) { parents[root.number] = old }
            else { owners.insert(root.owner) }
        }
        for row in candidates where row.parent != 0 {
            guard let parent = parents[row.parent], parent.owner == row.owner,
                  !parent.session.ended else { continue }
            if retained(row, parent: parent.id) == nil { owners.insert(row.owner) }
        }
        return owners
    }

    // Parents precede their direct children. An unresolved or cross-process
    // parent is never guessed. Keep retired entries until the window goes.
    private func apply(_ rows: [ListedWindow], omitted: Set<UInt32>, confirming: Set<UInt32>) throws {
        var missed = omitted
        let held = Set(rows.compactMap { row -> UInt32? in
            guard let app = apps[row.owner.app], row.excluded == nil,
                  row.info.valid, row.number != 0, history.shouldHold(row, app: app) else { return nil }
            return row.number
        })
        let candidates = rows.filter(eligible)
        let numbers = Set(candidates.map(\.number))
        let roots = Set(candidates.filter { $0.parent == 0 }.map(\.number))
        try removeEntries { !numbers.contains($0.key) }
        for row in candidates.sorted(by: { $0.parent < $1.parent }) {
            guard !stopped, !peer.ended else { return }
            var parent: UInt32 = 0
            if row.parent != 0 {
                guard roots.contains(row.parent), let base = entries[row.parent], base.owner == row.owner,
                      base.route.parent == 0 else {
                    try remove(row.number)
                    missed.insert(row.owner.app)
                    continue
                }
                // Closing the parent in the viewer also hides its sheets.
                guard !base.session.ended else {
                    try remove(row.number)
                    continue
                }
                parent = base.id
            }
            if instances[row.owner] == nil {
                guard instances.count < Int(UInt32.max) else { throw HostError.invalidMessage }
                instances[row.owner] = UInt32(instances.count + 1)
            }
            guard let instance = instances[row.owner] else { throw HostError.invalidMessage }
            guard let app = apps[row.owner.app], permitted(app) else { continue }
            let viewOnly = parent != 0 || row.role != 0 || !InputWindow.eligible(app)
            let route = WindowRoute(app: row.owner.app, instance: instance, parent: parent,
                                    role: row.role, viewOnly: viewOnly)
            if let entry = entries[row.number], route == entry.route, !retrying.contains(entry.id) {
                if confirming.contains(entry.id), pendingFailures.remove(entry.id) != nil {
                    try peer.send(.notice(2, "A Mac window could not be streamed. Show the app again to retry."))
                }
                try entry.session.update(row.info)
                continue
            }
            try remove(row.number)
            guard !stopped, !peer.ended else { return }
            guard let app = apps[row.owner.app], permitted(app) else { continue }
            let id = try allocate(row.number)
            let session = WindowSession(peer: peer, id: id, route: route, scale: scale)
            session.mayPublish = { [weak self] in
                guard let self else { return false }
                return self.apps[row.owner.app] == app && self.permitted(app) &&
                    self.available() && self.permission == true && self.source.authorized
            }
            let stream: any WindowStream
            do {
                stream = try source.attach(row, session: session) { [weak self] in
                    self?.streamFailed(row.number, id: id)
                }
            } catch {
                used.remove(id)
                missed.insert(row.owner.app)
                continue
            }
            session.onGeometryChange = { [weak self] in self?.input?.clearCaret(id) }
            session.onEnd = { [weak self, weak stream] in
                self?.input?.gone(id)
                stream?.stop()
                self?.dropPictures(id, app: row.owner.app)
            }
            entries[row.number] = Entry(id: id, owner: row.owner, route: route, session: session, stream: stream)
            try session.update(row.info)
        }
        guard !stopped, !peer.ended else { return }
        history.record(rows, apps: apps, held: held, offered: Set(entries.keys)) { row in
            if let reason = row.excluded { return reason.rawValue }
            if held.contains(row.number) { return "held" }
            guard row.number != 0, row.info.valid else { return "invalid" }
            guard numbers.contains(row.number) else {
                if row.info.points.width <= 1 || row.info.points.height <= 1 { return "tiny" }
                return row.onScreen == true ? "transparent-or-unconfirmed" : "unseen"
            }
            guard let entry = entries[row.number] else { return row.parent == 0 ? "attach-failed" : "no-parent" }
            if entry.session.ended { return "closed-or-failed" }
            return row.visible ? "taken" : "kept"
        }
        for id in missed.sorted() {
            guard let app = apps[id], warned.insert(app).inserted else { continue }
            try peer.send(.notice(1, "Some windows of \(app.name) could not be identified. Use them on the Mac."))
        }
    }
}
