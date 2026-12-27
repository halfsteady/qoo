import ApplicationServices
import CoreGraphics
import Foundation
import IOKit.pwr_mgt

// App mode accepts one viewer at a time until a local Stop. A picker
// selection belongs to just one connection.
@MainActor final class Sharing {
    enum Phase: String, CaseIterable {
        case idle = "Not sharing"
        case starting = "Starting…"
        case waiting = "Waiting for one viewer"
        case preparing = "Viewer connected · Checking shared apps…"
        case connected = "Viewer connected"
        case choosing = "Choose a window on this Mac"
        case sharing = "Sharing one window"
        case stopping = "Stopping…"
    }

    private(set) var phase = Phase.idle {
        didSet {
            #if QOO_PAIRING
            guard doorOrigin != nil, !sharingApps else { return }
            switch phase {
            case .connected: progress(.connected)
            case .choosing: progress(.picker)
            case .sharing: progress(.sharing)
            case .waiting: progress(.waiting)
            case .idle, .starting, .preparing, .stopping: break
            }
            #endif
        }
    }
    private(set) var viewer: String?
    private(set) var selection: String?
    private(set) var problem: String?
    var changed: (() -> Void)?
    private var server: Server?
    private var apps: (any AppAccess)?
    var sharingApps: Bool { apps != nil }
    var screen = { ScreenState(CGSessionCopyCurrentDictionary() as? [String: Any]) }
    var trusted = { AXIsProcessTrusted() }
    var makeWatch: (() -> ShareWatch)?
    var beginActivity: (() -> () -> Void)?
    private var stopWatch: (() -> Void)?
    private var endActivity: (() -> Void)?

    private func endSharing() {
        stopWatch?()
        stopWatch = nil
        endActivity?()
        endActivity = nil
        apps?.watch = nil
        apps = nil
        phase = .idle
    }

    private func checkTrust() -> Bool {
        apps?.watch?.mark(.ax)
        return trusted()
    }

    private func checkScreen() -> ScreenState {
        apps?.watch?.mark(.screen)
        return screen()
    }

    private(set) var allowInput = false
    private(set) var catalogExpired = false
    var canEnableInput: Bool { !catalogExpired && sharingApps && phase == .connected && viewer != nil }
    var inputStatus: InputStatus {
        guard canEnableInput, allowInput else { return .viewOnly }
        return checkTrust() ? .allowed : .forbidden
    }

    // Consent belongs to this connected viewer and is never persisted.
    func setAllowInput(_ on: Bool) {
        let permitted = on && canEnableInput && checkTrust()
        guard permitted != allowInput else { return }
        allowInput = permitted
        appsChanged()
    }

    // A local diagnostic only. A fresh inventory needs no viewer, stream,
    // input consent or mock keystroke. Never borrow a viewer's capture.
    private var typingTask: Task<Void, Never>?
    private var typingTimeout: Task<Void, Never>?
    private(set) var typingReport: String?
    var checkingTyping: Bool { typingTask != nil }
    var canCheckTyping: Bool { sharingApps && (phase == .waiting || phase == .connected) }

    private func resetCheck() {
        typingTask?.cancel()
        typingTimeout?.cancel()
        typingTask = nil
        typingTimeout = nil
        typingReport = nil
    }

    private func finishCheck(_ reason: InputReason?, trace: TypingTrace) {
        resetCheck()
        if canCheckTyping && checkScreen() == .available {
            apps?.history.typing(trace, reason: reason)
            if let reason {
                typingReport = reason.advice + " (" + reason.rawValue + ")"
            } else {
                typingReport = "TextEdit looks ready for typing with a connected viewer and the typing switch on."
            }
        }
        changed?()
    }

    func checkTyping() {
        checkTyping(delay: .seconds(3)) { target, trace in
            let driver = TextEditDriver()
            try await driver.inspect(target, trace: trace)
        }
    }

    func checkTyping(delay: Duration, timeout: Duration = .seconds(8),
                     inspect: @escaping @MainActor (InputWindow, TypingTrace) async throws -> Void) {
        guard canCheckTyping, !checkingTyping, let apps else { return }
        resetCheck()
        typingTask = Task { [weak self] in
            do { try await Task.sleep(for: delay) } catch { return }
            guard let self, !Task.isCancelled else { return }
            let trace = TypingTrace()
            self.typingTimeout = Task { [weak self] in
                do { try await Task.sleep(for: timeout) } catch { return }
                guard !Task.isCancelled else { return }
                self?.finishCheck(.timeout, trace: trace)
            }
            do {
                guard self.canCheckTyping, self.checkScreen() == .available else { throw InputReason.session }
                guard let catalog = await apps.lookupCatalog(),
                      let app = catalog.apps.first(where: InputWindow.eligible), apps.enabled(app)
                else { throw InputReason.scope }
                try Task.checkCancellation()
                guard self.checkTrust() else { throw InputReason.accessibility }
                guard let source = apps.makeSource(capture: {
                    catalog.capture && catalog.fresh(at: ProcessInfo.processInfo.systemUptime)
                }), source.authorized else { throw InputReason.capture }
                trace.begin(.inventory)
                let inventory = try await source.list([1: app])
                try Task.checkCancellation()
                guard self.canCheckTyping, self.checkScreen() == .available else { throw InputReason.session }
                guard apps.enabled(app) else { throw InputReason.scope }
                guard self.checkTrust() else { throw InputReason.accessibility }
                guard source.authorized else { throw InputReason.capture }
                let rows = inventory.windows.filter {
                    $0.owner.app == 1 && $0.layer == 0 && $0.excluded == nil && $0.parent == 0 && $0.role == 0
                }
                guard !rows.isEmpty else { throw InputReason.nodocument }
                guard rows.count == 1, let row = rows.first else { throw InputReason.multiple }
                try await inspect(InputWindow(id: row.number, number: row.number, owner: row.owner,
                                              app: app, size: row.info.points, geometry: 1), trace)
                if !Task.isCancelled { self.finishCheck(nil, trace: trace) }
            } catch {
                if !Task.isCancelled { self.finishCheck(error as? InputReason ?? .inventory, trace: trace) }
            }
        }
        changed?()
    }

    private var cancelWait: DispatchSemaphore?
    var startupTimeout: Duration = .seconds(4)
    private(set) var startup: ViewerStart?
    private var catalogTask: Task<Void, Never>?

    // Off on every launch. Only a viewer that completed HELLO qualifies.
    private(set) var keepAwake = false
    private var releaseDisplay: (() -> Void)?
    var holdDisplay: () -> (() -> Void)? = {
        var id = IOPMAssertionID(0)
        let kind = kIOPMAssertionTypePreventUserIdleDisplaySleep as CFString
        let reason = "Qoo Mac Host has a connected viewer" as CFString
        guard IOPMAssertionCreateWithName(kind, IOPMAssertionLevel(kIOPMAssertionLevelOn),
                                          reason, &id) == kIOReturnSuccess else { return nil }
        return { IOPMAssertionRelease(id) }
    }

    func setKeepAwake(_ on: Bool) {
        keepAwake = on
        updateDisplay()
        changed?()
    }

    private func updateDisplay() {
        guard keepAwake, viewer != nil, phase != .stopping else {
            releaseDisplay?()
            releaseDisplay = nil
            return
        }
        if releaseDisplay == nil {
            releaseDisplay = holdDisplay()
            if releaseDisplay == nil {
                keepAwake = false
                problem = "Cannot keep the display awake"
            }
        }
    }

    // Viewer HELLO is a program label supplied by the other end. Keep it
    // on one line and separate from the verified local account.
    static func label(_ text: String) -> String {
        let excluded = CharacterSet.controlCharacters.union(.newlines)
        let safe = text.unicodeScalars.lazy.filter { !excluded.contains($0) }.prefix(64)
        let value = String(String.UnicodeScalarView(safe)).trimmingCharacters(in: .whitespaces)
        return value.isEmpty ? "Unknown" : value
    }

    func start(folder: String? = nil, apps: (any AppAccess)? = nil) {
        guard phase == .idle else { return }
        #if QOO_PAIRING
        pairingRetry = nil
        #endif
        beginSharing(apps)
        listen(folder)
    }

    private func beginSharing(_ apps: (any AppAccess)?) {
        self.apps = apps
        if let apps {
            apps.watch = makeWatch?()
            stopWatch = apps.watch?.start()
            endActivity = beginActivity?()
        }
    }

    func appsChanged() {
        resetCheck()
        if let startup { startup.cancel() }
        else if sharingApps && server?.greetingDeadline != nil { server?.cancel() }
        else if sharingApps { server?.appsChanged() }
        changed?()
    }

    private func listen(_ folder: String?, failure: ViewerStart.Failure? = nil) {
        if sharingApps && checkScreen() != .available {
            endSharing()
            problem = "Mac session unavailable"
            changed?()
            return
        }
        let cancel = DispatchSemaphore(value: 0)
        cancelWait = cancel
        let watch = apps?.watch
        let timeout = sharingApps ? startupTimeout : nil
        problem = failure?.rawValue
        phase = .starting
        changed?()
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            do {
                let local = try Local(folder: folder)
                var failure: ViewerStart.Failure?
                try local.withViewer(cancelled: { cancel.wait(timeout: .now()) == .success }) {
                    DispatchQueue.main.async {
                        guard self.phase == .starting else { return }
                        self.phase = .waiting
                        self.changed?()
                    }
                } serve: { fd in
                    failure = try self.serveViewer(fd, timeout: timeout, watch: watch)
                }
                DispatchQueue.main.async { [failure] in self.finish(nil, folder: folder, failure: failure) }
            } catch {
                let message = String(describing: error)
                DispatchQueue.main.async { self.finish(message, folder: folder) }
            }
        }
    }

    nonisolated private func serveViewer(_ fd: Int32, timeout: Duration?, watch: ShareWatch?) throws -> ViewerStart.Failure? {
        // The worker owns the socket and account lock until the
        // last dispatch source retires. Never block the UI.
        let done = DispatchSemaphore(value: 0)
        if let timeout {
            let start = ViewerStart(timeout: timeout)
            guard try start.greet(fd) else { return nil }
            DispatchQueue.main.async { self.prepare(fd, start: start, done: done) }
            switch start.wait(fd) {
            case .claimed:
                if start.awaitServer(fd, done: done, watch: watch) { return .expired }
            case .failed(let reason):
                start.refuse(fd, reason)
                return reason
            case .stopped:
                ViewerStart.sendLast(fd, .bye(0, "Sharing was stopped on the Mac"))
            case .disconnected, .cancelled: return nil
            }
        } else {
            DispatchQueue.main.async { self.serve(fd, done: done) }
            done.wait()
        }
        return nil
    }

    private var stoppingBeforeServer: Bool {
        #if QOO_PAIRING
        phase == .stopping && activeLink != nil && server == nil
        #else
        false
        #endif
    }

    private func prepare(_ fd: Int32, start: ViewerStart, done: DispatchSemaphore) {
        guard phase == .waiting, let apps else { return start.cancel(stopped: stoppingBeforeServer) }
        startup = start
        guard checkScreen() == .available else { return stop() }
        apps.history.viewer(.preparing)
        phase = .preparing
        problem = nil
        changed?()
        catalogTask = Task { [weak self] in
            guard !Task.isCancelled else { return }
            let result = await apps.lookupCatalog()
            guard let self, !Task.isCancelled, self.startup === start else { return }
            guard let result else { return start.cancel(.unavailable) }
            guard self.checkScreen() == .available else { return self.stop() }
            guard result.fresh(at: ProcessInfo.processInfo.systemUptime) else { return start.cancel(.expired) }
            guard let prefix = start.claim() else { return }
            apps.history.viewer(.catalog)
            self.startup = nil
            self.catalogTask = nil
            self.serve(fd, done: done, initial: result, prefix: prefix, start: start)
        }
    }

    private func serve(_ fd: Int32, done: DispatchSemaphore, initial: AppCatalog? = nil,
                       prefix: Data = Data(), start: ViewerStart? = nil) {
        guard phase == (initial == nil ? .waiting : .preparing) else {
            // Stop may win the main-actor race just after the first viewer bytes.
            if stoppingBeforeServer && initial == nil {
                ViewerStart.sendLast(fd, .hello("qoo-mac/1"))
                ViewerStart.sendLast(fd, .bye(0, "Sharing was stopped on the Mac"))
            }
            done.signal()
            return
        }
        let next = Server(socket: fd)
        server = next
        #if QOO_PAIRING
        next.stopBridgedPictures = activeLink?.stopPictures
        #endif
        if let apps {
            let check = { [weak self] in self?.checkScreen() ?? .locked }
            next.screen = check
            next.greetingDeadline = start?.deadline
            next.makeSession = { [weak self, weak next] writer in
                try AppSession(apps: apps, available: { check() == .available }, initial: initial,
                               setExpired: { [weak self] expired in
                                   guard let self else { return }
                                   self.catalogExpired = expired
                                   if expired { self.allowInput = false }
                                   self.changed?()
                               },
                               discard: { [weak next] in next?.discard(window: $0, revoked: $1) ?? false },
                               inputStatus: { [weak self] in self?.inputStatus ?? .viewOnly },
                               output: writer)
            }
        }
        #if QOO_DOOR_TRIAL
        next.screen = screen
        #endif
        next.event = { [weak self] event in
            guard let self, self.phase != .stopping else { return }
            switch event {
            case .hello(let name):
                start?.markAnswered()
                self.apps?.history.viewer(.ready)
                self.viewer = Self.label(name)
            case .choosing: self.phase = .choosing
            case .inactive(let sleep):
                self.resetCheck()
                self.allowInput = false
                self.phase = .stopping
                self.problem = "Mac session unavailable"
                #if QOO_PAIRING
                self.finishDoor(sleep: sleep)
                #endif
            case .sharing(let name, let id):
                self.selection = "\(Self.label(name)) · window \(id)"
                self.phase = .sharing
            }
            self.updateDisplay()
            self.changed?()
        }
        next.completed = { [weak self] code in
            if let self {
                self.allowInput = false
                self.viewer = nil
                self.updateDisplay()
                if code != 0, self.phase != .stopping { self.problem = "Viewer session ended" }
            }
            done.signal()
        }
        do {
            try next.start()
            phase = .connected
            if !prefix.isEmpty { next.feed(prefix) }
            changed?()
        } catch {
            problem = "Cannot start viewer session"
            done.signal()
        }
    }

    func stopListener(_ state: ScreenState = .locked, sleep: Bool = false) {
        #if QOO_PAIRING
        if doorTask != nil {
            if phase == .stopping {
                if sleep { finishDoor(sleep: true) }
            } else if let server {
                server.stopSharing(state, sleep: sleep)
                if phase != .stopping { stop(sleep: sleep) } // already draining a viewer close
            } else {
                stop(sleep: sleep)
            }
            return
        }
        #endif
        if server == nil { stop() }
    }

    func stop(sleep: Bool = false) {
        guard phase != .idle && phase != .stopping else { return }
        phase = .stopping
        resetCheck()
        allowInput = false
        updateDisplay()
        startup?.cancel(stopped: stoppingBeforeServer)
        catalogTask?.cancel()
        cancelWait?.signal()
        server?.cancel()
        #if QOO_PAIRING
        finishDoor(sleep: sleep)
        #endif
        changed?()
    }

    private func finish(_ error: String?, folder: String?, failure: ViewerStart.Failure? = nil) {
        releaseViewer(error, failure: failure)
        if sharingApps && phase != .stopping && error == nil {
            listen(folder, failure: failure)
            return
        }
        endSharing()
        changed?()
    }

    private func releaseViewer(_ error: String?, failure: ViewerStart.Failure? = nil) {
        if let failure { apps?.history.viewer(failure == .expired ? .expired : .unavailable) }
        else if startup != nil { apps?.history.viewer(phase == .stopping ? .cancelled : .left) }
        startup = nil
        catalogTask?.cancel()
        catalogTask = nil
        resetCheck()
        if let error, phase != .stopping { problem = error }
        allowInput = false
        viewer = nil
        updateDisplay()
        selection = nil
        catalogExpired = false
        server = nil
        cancelWait = nil
    }

    #if QOO_PAIRING
    private var doorTask: Task<Void, Never>?
    private var doorTimeout: Task<Void, Never>?
    private var activeLink: DoorLink?
    var source = HostSource(info: Bundle.main.infoDictionary)
    private var updateFor: (site: DoorSite, id: String)?

    func updatePage(site: DoorSite?, id: String?) -> URL? {
        guard let updateFor, updateFor.site == site, updateFor.id == id else { return nil }
        return updateFor.site.approvalPage
    }

    // Server has stopped capture and queued the same final records as SSH.
    // Let the private pipe reach EOF. Only a blocked writer needs cancellation.
    private func finishDoor(sleep: Bool) {
        guard let doorTask else { return }
        guard activeLink != nil else { return doorTask.cancel() }
        guard doorTimeout == nil || sleep else { return }
        doorTimeout?.cancel()
        doorTimeout = Task { [weak server] in
            do { try await Task.sleep(for: .milliseconds(sleep ? 180 : 900)) }
            catch { return }
            server?.cancel() // also release a stalled local output source
            doorTask.cancel()
        }
    }

    var progress: (TrialStage) -> Void = { _ in }
    private(set) var doorOrigin: String?
    private(set) var pairingRetry: (site: DoorSite, id: String, apps: Bool)?
    #endif
}

#if QOO_PAIRING
extension Sharing {
    // Only a local button can enter this path. Pairing, launch and the
    // SSH listener never supply an origin or start a door task.
    func startDoor(site: DoorSite, id: String, store: any PairStore,
                   apps: (any AppAccess)? = nil, folder: String? = nil) {
        guard phase == .idle else { return }
        pairingRetry = nil
        if apps == nil { progress(.starting) }
        guard checkScreen() == .available else {
            if apps == nil { progress(.shareFailed) }
            problem = "Mac session unavailable"
            changed?()
            return
        }
        beginSharing(apps)
        phase = .starting
        doorOrigin = site.origin
        problem = nil
        doorTask = Task {
            defer {
                if apps == nil { progress(problem == nil ? .ended : .shareFailed) }
                doorTimeout?.cancel()
                doorTimeout = nil
                doorTask = nil
                doorOrigin = nil
                endSharing()
                changed?()
            }
            do {
                try Task.checkCancellation()
                let lock = try Local(folder: folder).directory(create: true)
                defer { close(lock) }
                guard flock(lock, LOCK_EX | LOCK_NB) == 0 else {
                    problem = "A sharing session is already running"
                    return
                }
                let pair: DevicePair
                do {
                    pair = try await store.load(site, id: id)
                    guard pair.site == site, pair.id == id else { throw DoorFailure.unexpected }
                } catch {
                    if !Task.isCancelled {
                        pairingRetry = (site, id, apps != nil)
                        problem = "Couldn’t read the saved pairing. Check Keychain, then choose Try Again."
                    }
                    return
                }
                await shareThroughDoor(pair, store: store)
            } catch {
                if !Task.isCancelled {
                    problem = (error as? LocalError)?.description ?? "Check this Mac’s pairing and Keychain access."
                }
            }
        }
        changed?()
    }

    private func visitDoor(_ pair: DevicePair, viewerStarted: inout ContinuousClock.Instant?) async throws -> ViewerStart.Failure? {
        let link = try await DoorLink.connect(pair, source: source)
        defer { link.close() }
        try Task.checkCancellation()
        // Keep the result after Stop, but replace it at every successful
        // handshake, including an older door with no source information.
        updateFor = link.offeredSource?.isNewer(than: source) == true ? (pair.site, pair.id) : nil
        phase = .waiting
        problem = nil
        changed?()
        // The door has no attached viewer until the first binary data.
        // Do not emit HELLO or start the viewer timeout before then.
        let first = try await withTaskCancellationHandler {
            try await link.read()
        } onCancel: { link.close() }
        try Task.checkCancellation()
        guard checkScreen() == .available else {
            problem = "Mac session unavailable"
            stop()
            return nil
        }
        viewerStarted = .now
        let timeout = sharingApps ? startupTimeout : nil
        let watch = apps?.watch
        activeLink = link
        defer { activeLink = nil }
        return try await DoorPipe.run(link, first: first) { [self] fd in
            try serveViewer(fd, timeout: timeout, watch: watch)
        }
    }

    private func shareThroughDoor(_ pair: DevicePair, store: any PairStore) async {
        var attempt = 0
        while !Task.isCancelled && phase != .stopping {
            guard checkScreen() == .available else {
                problem = "Mac session unavailable"
                return
            }
            let began = ContinuousClock.now
            let end: DoorEnd
            var failure: ViewerStart.Failure?
            var viewerStarted: ContinuousClock.Instant?
            do {
                failure = try await visitDoor(pair, viewerStarted: &viewerStarted)
                end = .finished
            } catch { end = DoorEnd(error) }
            releaseViewer(nil, failure: failure)
            if end == .removed {
                updateFor = nil
                phase = .stopping
                changed?()
                do {
                    try await store.forget(pair.site, id: pair.id)
                    problem = "Removed by qoo. This Mac forgot the pairing."
                } catch { problem = "Removed by qoo. Forget this pairing on the Mac too." }
                return
            }
            guard !Task.isCancelled, phase != .stopping else { return }
            let delay: Duration
            switch end {
            case .finished:
                guard sharingApps else { return }
                // Waiting for a viewer doesn't count as a healthy session.
                // Even a delayed first HELLO may fail immediately at startup.
                let served = viewerStarted?.duration(to: .now) ?? .zero
                delay = served < .seconds(5) ? .seconds(1) : .zero
                attempt = 0
            case .retry, .limited:
                if !sharingApps { progress(.retrying) }
                if ContinuousClock.now - began > .seconds(30) { attempt = 0 }
                delay = end.delay(attempt: attempt)
                attempt = min(attempt + 1, 5)
                problem = end == .limited ? "Too many requests. Retrying in a minute." : "Connection lost. Retrying…"
            case .refused:
                problem = "Check the Tailscale owner account and pairing on qoo."
                return
            case .replaced:
                problem = "This Mac connected to qoo again elsewhere. Sharing here stopped."
                return
            case .invalid:
                problem = "Couldn’t start a viewer. Check the site and pairing."
                return
            case .removed: return
            }
            phase = .starting
            changed?()
            if delay > .zero {
                do { try await Task.sleep(for: delay) } catch { return }
            }
        }
    }
}
#endif
