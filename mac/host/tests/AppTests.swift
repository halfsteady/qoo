import Foundation
import Synchronization

// This catalog has no connection to Launch Services, real apps or permissions.
@MainActor final class FakeApps: AppAccess {
    var allowed = [SharedApp]()
    var watch: ShareWatch?
    var history = WindowHistory()
    var source: (any WindowSource)?
    var live = Set<SharedApp>()
    var opened = [SharedApp]()
    var asked = [SharedApp]()
    var png = Data()
    var hold = false
    var validating = false
    var valid = true
    var pendingCatalog: CheckedContinuation<AppCatalog?, Never>?
    var blockCatalog = false
    var unavailable = false
    var useCaptureGate = false
    var lookups = 0
    func lookupCatalog() async -> AppCatalog? {
        lookups += 1
        if unavailable { return nil }
        if blockCatalog {
            return await withCheckedContinuation { pendingCatalog = $0 }
        }
        return AppCatalog(apps: allowed, running: live, capture: source?.authorized == true)
    }

    var localCatalog: AppCatalog? { AppCatalog(apps: allowed, running: live, capture: source?.authorized == true) }
    func makeSource(capture: @escaping () -> Bool) -> (any WindowSource)? {
        if useCaptureGate { (source as? FakeWindows)?.captureGate = capture }
        return source
    }
    func enabled(_ app: SharedApp) -> Bool { allowed.contains(app) }
    func icon(_ app: SharedApp) -> Data { asked.append(app); return png }
    func validateForOpen(_ app: SharedApp) async -> Bool {
        validating = true
        while hold { try? await Task.sleep(for: .milliseconds(5)) }
        validating = false
        return valid
    }
    func open(_ app: SharedApp, completion: @escaping @MainActor @Sendable (Bool) -> Void) {
        opened.append(app)
        completion(true)
    }
}

extension MenuTests {
    // Inspect a freshly built test bundle on disk, without launching it.
    static func checkIdentity(_ url: URL) throws {
        guard let app = SharedApp.read(url) else { throw VideoError("Bundle identity unavailable") }
        guard let executable = Bundle.main.executableURL, let rule = SharedApp.signingRequirement(executable)
        else { throw VideoError("Missing test executable identity") }
        let fixture = SharedApp(bundle: "fixture", name: "fixture", path: executable.path, requirement: rule)
        try check(fixture.matchesProcess(getpid()) && !app.matchesProcess(getpid()))
        let started = ContinuousClock.now
        for _ in 0..<100 {
            try check(app.matches() && fixture.matchesProcess(getpid()))
        }
        print("100 basic bundle and running test process checks", started.duration(to: .now))
        print("PASS running test process matches its own requirement and rejects another signed app")
        let start = ContinuousClock.now
        try check(app.matches(checkExecutable: true))
        print("Executable and requirement check", start.duration(to: .now))
        let all = ContinuousClock.now
        try check(app.matches(full: true))
        print("Full check", all.duration(to: .now))
        let copy = try JSONDecoder().decode(SharedApp.self, from: JSONEncoder().encode(app))
        try check(copy == app && copy.matches())
        let wrong = SharedApp(bundle: "org.fixture.unrelated", name: app.name, path: app.path,
                              requirement: app.requirement)
        try check(!wrong.matches())
        let missing = SharedApp(bundle: app.bundle, name: app.name, path: app.path, requirement: Data())
        try check(!missing.matches())
        print("PASS signed app identity round trip, changed identifier and missing requirement")
    }

    static func appChecks(folder: String) async throws {
        let one = SharedApp(bundle: "org.fixture.one", name: "One", path: "/fake/One.app", requirement: Data([1]))
        let two = SharedApp(bundle: "org.fixture.two", name: "Two", path: "/fake/Two.app", requirement: Data([2]))
        let suite = "org.fixture." + UUID().uuidString
        guard let store = UserDefaults(suiteName: suite) else { throw VideoError("No test store") }
        defer { store.removePersistentDomain(forName: suite) }
        let library = AppLibrary(defaults: store)
        try check(library.choices.isEmpty)
        library.add(one)
        try check(!library.choices[0].enabled)
        library.toggle(0)
        let restored = AppLibrary(defaults: store)
        try check(restored.choices.count == 1 && restored.choices[0].enabled)
        try check(restored.allowed.isEmpty) // A missing path never authorizes a launch.
        restored.add(one)
        try check(restored.choices.count == 1 && !restored.choices[0].enabled)
        restored.forgetUnchecked()
        try check(AppLibrary(defaults: store).choices.isEmpty)
        print("PASS local choices start empty, persist, replace unchecked and reject missing apps")

        try check(!restored.readyAtLaunch(verify: { _ in true }))
        try check(restored.launchMenu.details == nil)
        restored.add(one, enabled: true)
        try check(restored.launchMenu.title == "Automatically Share One on Launch")
        restored.setLaunchApps([two])
        try check(!restored.shareOnLaunch)
        restored.setLaunchApps([one])
        let nextLaunch = AppLibrary(defaults: store)
        try check(nextLaunch.readyAtLaunch(verify: { $0 == one }))
        nextLaunch.add(two)
        try check(nextLaunch.shareOnLaunch && nextLaunch.launchMenu.details == "One · org.fixture.one")
        nextLaunch.toggle(1)
        try check(nextLaunch.launchMenu.title == "Automatically Share One and Two on Launch")
        let long = SharedApp(bundle: "org.fixture.long", name: "A long application name\nhere",
                             path: "/fake/Long.app", requirement: Data([4]))
        nextLaunch.add(long, enabled: true)
        try check(nextLaunch.launchMenu.title == "Automatically Share One, Two and 1 More on Launch")
        try check(nextLaunch.launchMenu.details == "One · org.fixture.one\nTwo · org.fixture.two\nA long application namehere · org.fixture.long")
        nextLaunch.toggle(2)
        nextLaunch.toggle(1)
        try check(!nextLaunch.shareOnLaunch)
        nextLaunch.setLaunchApps([one])
        try check(!nextLaunch.readyAtLaunch(verify: { _ in false }) && !nextLaunch.shareOnLaunch)
        nextLaunch.setLaunchApps([one])
        let changed = SharedApp(bundle: one.bundle, name: one.name, path: one.path, requirement: Data([3]))
        nextLaunch.add(changed, enabled: true)
        try check(!AppLibrary(defaults: store).shareOnLaunch)
        nextLaunch.setLaunchApps([changed])
        nextLaunch.setLaunchApps([])
        try check(!AppLibrary(defaults: store).shareOnLaunch)
        print("PASS launch sharing defaults off, persists only reviewed apps and clears on a changed choice or identity")

        let apps = FakeApps()
        var packets = [Packet]()
        var reader = Framer()
        let session = try AppSession(apps: apps, available: { true }) { data in
            try reader.feed(data) { packet in packets.append(packet); return true }
        }
        apps.allowed = [one]
        try session.refresh()
        try check(packets.map(\.kind) == [1])
        try session.receive(id: 0, message: .hello(0, "fake", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .ping(33))
        try check(packets.map(\.kind) == [1, 3, 0x10, 0x50])
        try check(packets[2] == Host.app(one.bundle, one.name, false).packet(id: 1))
        try session.receive(id: 0, message: .show(true))
        apps.allowed.append(two)
        try session.refresh()
        apps.live.insert(two)
        try session.refresh()
        try check(session.shown == [1, 2] && apps.opened.isEmpty)
        try check(packets.last == Host.app(two.bundle, two.name, true).packet(id: 2))
        try session.receive(id: 42, message: .open)
        try session.receive(id: 42, message: .show(true))
        try session.receive(id: 42, message: .icon)
        try check(packets.suffix(3).map(\.kind) == [0x25, 0x25, 0x11])
        try check(packets.last?.body.isEmpty == true && apps.asked.isEmpty && apps.opened.isEmpty)
        apps.png = Data([1, 2, 3])
        try session.receive(id: 1, message: .icon)
        try check(packets.last?.body == apps.png && apps.asked == [one])
        apps.png = Data(count: 1_048_577)
        try session.receive(id: 2, message: .icon)
        try check(packets.last?.body.isEmpty == true)
        print("PASS APP before PONG, SHOW all across later apps, running updates, denied IDs and ICON limits")

        try session.receive(id: 0, message: .show(false))
        try check(session.shown.isEmpty)
        try session.receive(id: 1, message: .open)
        try await wait { apps.opened == [one] }
        try check(session.shown == [1])
        apps.hold = true
        try session.receive(id: 2, message: .open)
        try await wait { apps.validating }
        try await wait { packets.last == (try? Host.notice(1, "Checking Two before opening it").packet()) }
        apps.allowed = [one]
        try session.refresh()
        try check(packets.last?.kind == 0x12 && packets.last?.id == 2)
        apps.allowed.append(two)
        try session.refresh()
        try check(packets.last?.id == 3 && session.shown == [1])
        apps.hold = false
        try await wait { !apps.validating }
        try session.receive(id: 2, message: .open)
        try check(packets.last?.kind == 0x25 && apps.opened == [one])
        apps.valid = false
        let before = packets.count
        try session.receive(id: 3, message: .open)
        try await wait { packets.count > before }
        try check(packets.last?.kind == 0x25 && apps.opened == [one])
        try session.restrictSharing(.locked)
        try check(session.peer.ended && session.shown == [1, 3])
        try check(packets.last?.kind == 2 && packets.last?.body.first == 3)
        try check(packets.contains(try Host.status(false, .viewOnly, 1, false).packet()))
        print("PASS OPEN checked after validation, slow check notice, stale IDs, failed signatures and lock")

        try await renewalChecks()
        try await startupChecks(folder: folder)
        let local = try Local(folder: folder)
        let host = Sharing()
        var state = ScreenState.available
        host.screen = { state }
        var trusted = false
        host.trusted = { trusted }
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        for attempt in 0..<2 {
            let file = FileHandle(fileDescriptor: try local.connectViewer(), closeOnDealloc: true)
            try await wait { host.phase == .connected }
            host.setAllowInput(true)
            try check(!host.allowInput)
            var body = Body()
            body.put(UInt32(0x514d4143))
            body.put(UInt16(1))
            body.put(UInt16(0))
            try body.string("viewer")
            for v: Float in [0, 0, 1] { try body.float(v) }
            body.byte(1)
            body.byte(1)
            try file.write(contentsOf: Packet(kind: 0x101, id: 0, body: body.data).framed())
            try await wait { host.viewer == "viewer" }
            try check(host.inputStatus == .viewOnly && !host.allowInput)
            let full = AccessReport(screen: true, control: true)
            try check(host.headline(chosen: true, access: full, status: host.inputStatus) == "Connected · View only")
            trusted = false
            host.setAllowInput(true)
            try check(host.inputStatus == .viewOnly)
            trusted = true
            try check(host.inputStatus == .viewOnly)
            host.setAllowInput(true)
            try check(host.inputStatus == .allowed)
            try check(host.headline(chosen: true, access: full, status: host.inputStatus).contains("input allowed"))
            if attempt == 1 {
                trusted = false
                try check(host.inputStatus == .forbidden)
                // The last guide report still says yes. Current trust wins.
                try check(host.headline(chosen: true, access: full, status: host.inputStatus) == "Connected · View only")
            }
            try file.close()
            try await wait { host.phase == .waiting }
            try check(host.sharingApps && host.viewer == nil && !host.allowInput)
        }
        let file = FileHandle(fileDescriptor: try local.connectViewer(), closeOnDealloc: true)
        try await wait { host.phase == .connected }
        state = .locked
        try await wait { host.phase == .idle }
        try file.close()
        try check(!host.sharingApps)
        state = .available
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        host.stop()
        try await wait { host.phase == .idle }
        try check(!host.sharingApps)
        let source = FakeWindows()
        apps.source = source
        apps.allowed = [SharedApp(bundle: "com.apple.TextEdit", name: "TextEdit",
                                  path: "/System/Applications/TextEdit.app", requirement: Data([1]))]
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        var inspected = [UInt32]()
        var lines = [String]()
        apps.history = WindowHistory { lines.append($0) }
        func attempt(_ failure: InputReason? = nil) async throws -> String {
            host.checkTyping(delay: .zero) { target, trace in
                trace.begin(.document)
                inspected.append(target.number)
                if let failure { throw failure }
            }
            try await wait { !host.checkingTyping }
            return host.typingReport ?? ""
        }
        trusted = false
        try check(await attempt().hasSuffix("(accessibility)"))
        trusted = true
        try check(await attempt().hasSuffix("(capture)"))
        source.authorized = true
        try check(await attempt().hasSuffix("(nodocument)"))
        let row = ListedWindow(number: 11, owner: WindowOwner(app: 1, pid: 3, launched: .distantPast),
                               info: WindowInfo(points: CGSize(width: 400, height: 300), title: "private"))
        source.rows = [row, row]
        try check(await attempt().hasSuffix("(multiple)") && inspected.isEmpty)
        source.rows = [row]
        try check(await attempt(.offscreen).hasSuffix("(offscreen)"))
        try check(await attempt().contains("looks ready"))
        try check(inspected == [11, 11] && source.streams.isEmpty && !host.allowInput && host.viewer == nil)
        try check(lines.count == 6 && lines.last?.hasPrefix("typing=ready ms=") == true)
        try check(lines[4].hasPrefix("typing=offscreen ms=") && lines[4].contains(" document_ms="))
        try check(!lines.contains { $0.contains("private") })
        source.hold = true
        host.checkTyping(delay: .zero, timeout: .milliseconds(40)) { target, _ in inspected.append(target.number) }
        try await wait { source.holding && !host.checkingTyping }
        try check(host.typingReport?.hasSuffix("(timeout)") == true && lines.count == 7)
        try check(lines[6].hasPrefix("typing=timeout ms=") && lines[6].contains(" inventory_ms="))
        source.hold = false
        try await wait { !source.holding }
        source.hold = true
        host.checkTyping(delay: .zero) { target, _ in inspected.append(target.number) }
        try await wait { source.holding }
        apps.allowed.removeAll()
        host.appsChanged()
        source.hold = false
        try await wait { !source.holding }
        try check(host.typingReport == nil && inspected.count == 2)
        host.checkTyping(delay: .milliseconds(20)) { target, _ in inspected.append(target.number) }
        host.stop()
        try await wait { host.phase == .idle }
        try check(!host.checkingTyping && host.typingReport == nil && inspected.count == 2)
        try check(lines.count == 7)
        print("PASS local check without viewer or capture, timeout progress and no late or cancelled logs")
        print("PASS relisten after two disconnects, lock ends sharing, explicit restart and Stop")
    }

    private enum Renewal { case recover, expire, revoke, captureOff }
    static func renewalChecks() async throws {
        for mode in [Renewal.recover, .expire, .revoke, .captureOff] {
            try await renewal(mode)
        }
        print("PASS held catalog keeps ids and credit, drops input, resumes with a key picture and expires once")
        print("PASS local uncheck while held and confirmed capture denial immediately remove streams")
    }

    private static func renewal(_ mode: Renewal) async throws {
        let apps = FakeApps(), source = FakeWindows()
        let app = SharedApp(bundle: "com.apple.TextEdit", name: "TextEdit",
                            path: "/System/Applications/TextEdit.app", requirement: Data([1]))
        apps.allowed = [app]
        apps.source = source
        apps.useCaptureGate = true
        apps.blockCatalog = true
        let owner = WindowOwner(app: 1, pid: 3, launched: .distantPast)
        let info = WindowInfo(points: CGSize(width: 600, height: 500), title: "test")
        source.rows = [ListedWindow(number: 11, owner: owner, info: info)]
        var now: TimeInterval = 0
        func snapshot(_ start: TimeInterval, capture: Bool = true) -> AppCatalog {
            AppCatalog(apps: [app], running: [app], capture: capture, started: start)
        }
        var packets = [Packet](), reader = Framer()
        var typing = true
        var changes = [Bool]()
        let session = try AppSession(apps: apps, available: { true }, initial: snapshot(0),
                                     now: { now }, setExpired: { expired in
                                         changes.append(expired)
                                         if expired { typing = false }
                                     }, inputStatus: { typing ? .allowed : .viewOnly }) { data in
            try reader.feed(data) { packets.append($0); return true }
        }
        func complete(_ result: AppCatalog?) {
            apps.pendingCatalog?.resume(returning: result)
            apps.pendingCatalog = nil
        }
        defer { session.shutdown(); complete(nil) }
        try session.receive(id: 0, message: .hello(0, "fake", 0, 0, 1, [1]))
        try session.receive(id: 0, message: .show(true))
        try session.tick()
        try await wait { source.streams[11] != nil }
        let stream = source.streams[11]!
        try check(source.verified == [owner] && stream.session.mayPublish())
        let key = try AccessUnit(avc: [1, 0x65], prefix: 1) { [Data([7]), Data([8])] }
        let delta = try AccessUnit(avc: [1, 0x41], prefix: 1) { [] }
        let window = stream.session
        let token = window.generation
        try window.publish(key, captured: 1, generation: token)
        try window.publish(delta, captured: 2, generation: token)
        try check(!window.ready && !window.needsKey)
        var requests = [Bool]()
        window.pictureDue = { requests.append($0) }
        let before = packets.count
        now = 1
        try session.tick()
        try await wait { apps.pendingCatalog != nil }
        if mode == .captureOff {
            complete(snapshot(1, capture: false))
            try await wait { stream.stopped }
            try check(packets.suffix(2) == [Host.windowGone.packet(id: 11), Host.status(false, .viewOnly, 0, false).packet()])
            try check(session.shown == [1] && !source.authorized)
            return
        }
        now = 2
        try session.tick()
        try check(window.mayPublish() && apps.lookups == 1)
        now = 3
        try check(!window.mayPublish())
        let point = Location(x: 12, y: 20, geometry: 1, held: 0)
        let actor = ActorID(cursor: 3, who: 1)
        try session.receive(id: 11, message: .button(actor, 1, point, 0, true))
        try session.receive(id: 11, message: .key(actor, 2, 0, 97, true, false, 0, "a"))
        try session.receive(id: 11, message: .scroll(actor, 3, point, 0, 1, false, false))
        try session.receive(id: 1, message: .open)
        try session.tick()
        let drops = try (1...3).map { try Host.result(UInt32($0), 4).packet(id: 11) }
        let retry = try Host.notice(1, "The Mac is still checking its shared apps. Try again.").packet()
        try check(Array(packets.dropFirst(before)) == drops + [retry])
        try check(!stream.stopped && session.shown == [1] && apps.lookups == 1 && typing)
        try check(changes.isEmpty && source.authorized && apps.opened.isEmpty)
        if mode == .revoke {
            apps.allowed = []
            try session.refresh()
            try check(stream.stopped && session.shown.isEmpty)
            try check(packets.suffix(2) == [Host.windowGone.packet(id: 11), Host.appGone.packet(id: 1)])
            return
        }
        let afterInput = packets.count
        now = mode == .expire ? 9.99 : 5
        try session.tick()
        try window.publish(delta, captured: 3, generation: token)
        try check(packets.count == afterInput && !stream.stopped)
        if mode == .expire {
            now = 10
            try session.tick()
            try session.tick()
            try session.refresh()
            let expired = try Host.notice(1, "The Mac cannot check its shared apps.").packet()
            try check(Array(packets.dropFirst(afterInput)) == [expired, Host.windowGone.packet(id: 11),
                                                               Host.appGone.packet(id: 1)])
            try check(changes == [true] && !typing && stream.stopped && session.shown.isEmpty)
        }
        let beforeLate = packets.count
        complete(snapshot(1))
        try await wait { (try? session.tick()) != nil && apps.pendingCatalog != nil }
        try check(packets.count == beforeLate && !window.mayPublish() && apps.lookups == 2)
        complete(snapshot(now))
        if mode == .expire {
            try await wait { session.shown == [2] }
            try check(changes == [true, false] && !typing)
            try check(packets.contains(Host.status(true, .viewOnly, 0, false).packet()))
            try check(!packets.contains(Host.status(false, .viewOnly, 0, false).packet()))
            return
        }
        try await wait { !requests.isEmpty }
        try check(requests == [true] && changes.isEmpty && typing && window.mayPublish())
        try check(!window.ready && window.needsKey && packets.count == beforeLate)
        try session.receive(id: 11, message: .shown(1, 0))
        try check(window.ready && window.needsKey && source.streams[11] === stream && !stream.stopped)
        try window.publish(delta, captured: 4, generation: token)
        try check(packets.count == beforeLate)
        try window.publish(key, captured: 5, generation: window.generation)
        let picture = packets.last!
        var fields = Fields(picture.body)
        try check(picture.kind == 0x22 && picture.id == 11 && !window.ready)
        try check(fields.u32() == 3 && fields.u32() == 1 && fields.u32() == 0)
        try check(fields.u8() == 1 && fields.flag())
    }

    static func startupChecks(folder: String) async throws {
        let local = try Local(folder: folder)
        let host = Sharing()
        host.screen = { .available }
        let apps = FakeApps()
        apps.allowed = [SharedApp(bundle: "org.fixture.fake", name: "Fake", path: "/fake", requirement: Data([1]))]
        var body = Body()
        body.put(UInt32(0x514d4143))
        body.put(UInt16(1))
        body.put(UInt16(0))
        try body.string("probe")
        for v: Float in [0, 0, 1] { try body.float(v) }
        body.byte(1)
        body.byte(1)
        var ping = Body()
        ping.put(UInt64(42))
        let request = try Packet(kind: 0x101, id: 0, body: body.data).framed() +
            Packet(kind: 0x150, id: 0, body: ping.data).framed()
        let greeting = try Host.hello("qoo-mac/1").packet().framed()

        func connect(_ prefix: Int? = nil) throws -> FileHandle {
            let file = FileHandle(fileDescriptor: try local.connectViewer(), closeOnDealloc: true)
            // Intentionally hold main until the worker sends HELLO.
            var event = pollfd(fd: file.fileDescriptor, events: Int16(POLLIN), revents: 0)
            try check(poll(&event, 1, 1000) == 1)
            try check(file.readData(ofLength: greeting.count) == greeting)
            try file.write(contentsOf: request.prefix(prefix ?? request.count))
            return file
        }

        func releaseCatalog() {
            let late = AppCatalog(apps: apps.allowed, running: [], capture: false)
            apps.pendingCatalog?.resume(returning: late)
            apps.pendingCatalog = nil
        }

        let events = Mutex([String]())
        host.makeWatch = {
            ShareWatch(interval: .milliseconds(20), warnAfter: 0.1, disconnectAfter: 0.3) { line in
                events.withLock { $0.append(line) }
            }
        }
        var activities = 0
        host.beginActivity = {
            activities += 1
            return { activities -= 1 }
        }
        var lines = [String]()
        apps.history = WindowHistory { lines.append($0) }
        apps.blockCatalog = true
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        let first = try connect()
        try await wait { apps.pendingCatalog != nil && host.phase == .preparing }
        try check(!host.canEnableInput && host.viewer == nil)
        try first.close()
        try await wait { host.phase == .waiting }
        apps.blockCatalog = false
        let second = try connect()
        try await wait { host.viewer == "probe" }
        releaseCatalog()
        var packets = [Packet](), framer = Framer()
        try await wait {
            var event = pollfd(fd: second.fileDescriptor, events: Int16(POLLIN), revents: 0)
            if poll(&event, 1, 0) == 1 {
                let data = second.availableData
                try? framer.feed(data) { packets.append($0); return true }
            }
            return packets.count >= 3
        }
        try check(packets.map(\.kind) == [3, 0x10, 0x50])
        try check(packets.last == Host.pong(42).packet())
        try check(host.viewer == "probe" && !host.allowInput)
        try check(lines == ["viewer=preparing", "viewer=left", "viewer=preparing", "viewer=catalog", "viewer=ready"])
        // Stall main after READY, leaving only the worker able to close
        // the connection. Recovery must not reuse this viewer's identity.
        try check(activities == 1 && apps.watch != nil)
        apps.watch?.mark(.attach)
        apps.watch?.catalog(.capture)
        apps.watch?.scan(.rows)
        var blocked = pollfd(fd: second.fileDescriptor, events: Int16(POLLIN), revents: 0)
        try check(poll(&blocked, 1, 2000) == 1 && second.readData(ofLength: 1).isEmpty)
        try await wait { host.phase == .waiting && events.withLock { $0.count >= 2 } }
        let reports = events.withLock { $0 }
        try check(reports.count == 2 && reports[0].hasPrefix("main=stalled at=attach seconds="))
        try check(reports[0].hasSuffix(" catalog=capture scan=rows") && reports[1].hasPrefix("main=recovered seconds="))
        try second.close()
        try check(host.viewer == nil && activities == 1)
        let after = try connect()
        try await wait { host.viewer == "probe" }
        host.stop()
        try await wait { host.phase == .idle }
        try after.close()
        try check(activities == 0 && apps.watch == nil)
        host.makeWatch = nil
        host.screen = { .locked }
        host.start(folder: folder, apps: apps)
        try check(host.phase == .idle && activities == 0)
        host.screen = { .available }
        print("PASS main stall after READY, one report and recovery, EOF, reconnect, activity released on Stop and lock")

        host.startupTimeout = .milliseconds(400)
        apps.blockCatalog = true
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        let stalled = try connect()
        try await wait { apps.pendingCatalog != nil }
        try await wait { host.phase == .waiting && host.problem != nil }
        try check(lines.last == "viewer=expired")
        try check(try stalled.readToEnd() == Host.bye(3, ViewerStart.Failure.expired.rawValue).packet().framed())
        try stalled.close()
        releaseCatalog()
        apps.unavailable = true
        let unavailable = try connect()
        try await wait { host.phase == .waiting && host.problem == ViewerStart.Failure.unavailable.rawValue }
        try check(try unavailable.readToEnd() == Host.bye(3, ViewerStart.Failure.unavailable.rawValue).packet().framed())
        try check(lines.last == "viewer=unavailable")
        try unavailable.close()
        apps.unavailable = false

        let split = try connect(7)
        try await wait { apps.pendingCatalog != nil && host.startup?.buffered == 7 }
        releaseCatalog()
        try await wait { host.phase == .connected }
        try check(host.viewer == nil)
        try split.write(contentsOf: request.dropFirst(7))
        try await wait { host.viewer == "probe" }
        try split.close()
        try await wait { host.phase == .waiting }
        let revoked = try connect()
        try await wait { apps.pendingCatalog != nil }
        host.appsChanged()
        try await wait { host.phase == .waiting }
        releaseCatalog()
        try revoked.close()
        let stopped = try connect()
        try await wait { apps.pendingCatalog != nil }
        host.stop()
        try await wait { host.phase == .idle }
        try stopped.close()
        releaseCatalog()
        try check(host.viewer == nil && !host.allowInput)
        try check(lines.last == "viewer=cancelled")

        apps.blockCatalog = false
        host.start(folder: folder, apps: apps)
        try await wait { host.phase == .waiting }
        let silent = FileHandle(fileDescriptor: try local.connectViewer(), closeOnDealloc: true)
        try await wait { host.phase == .connected }
        try check(silent.readData(ofLength: greeting.count) == greeting)
        // Hold main after handoff. Only the worker can shut the socket down.
        var eof = pollfd(fd: silent.fileDescriptor, events: Int16(POLLIN), revents: 0)
        try check(poll(&eof, 1, 1500) == 1 && silent.readData(ofLength: 1).isEmpty)
        try await wait { host.phase == .waiting }
        try silent.close()
        host.stop()
        try await wait { host.phase == .idle }
        print("PASS worker HELLO, stalled catalog EOF, reconnect, STATUS/APP/PONG order, deadline, revoke and Stop")
    }
}
