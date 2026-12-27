import Foundation

@MainActor private final class TrialApps: AppAccess {
    let history = WindowHistory()
    var watch: ShareWatch?
    var localCatalog: AppCatalog? { AppCatalog(apps: [], running: [], capture: false) }
    var hold = false
    func lookupCatalog() async -> AppCatalog? {
        if hold { try? await Task.sleep(for: .seconds(5)) }
        return localCatalog
    }
    func makeSource(capture: @escaping () -> Bool) -> (any WindowSource)? { nil }
    func enabled(_ app: SharedApp) -> Bool { false }
    func icon(_ app: SharedApp) -> Data { Data() }
    func validateForOpen(_ app: SharedApp) async -> Bool { false }
    func open(_ app: SharedApp, completion: @escaping @MainActor @Sendable (Bool) -> Void) {
        fatalError("Unexpected open")
    }
}

extension DoorTests {
    @MainActor static weak var fixturePeer: Connection?
    @MainActor static weak var fixtureOutput: Output?

    @MainActor static func sharing(_ site: DoorSite, id: String, store: MemoryPairs, folder: String) async throws {
        let host = Sharing()
        host.screen = { .available }
        host.trusted = { true }
        func check(_ value: Bool, line: Int = #line) throws {
            if !value {
                diagnostic("Door host check failed at line \(line)")
                throw DoorFailure.unexpected
            }
        }
        func wait(_ ready: () -> Bool, line: Int = #line) async throws {
            for _ in 0..<700 {
                if ready() { return }
                try await Task.sleep(for: .milliseconds(10))
            }
            diagnostic("Timeout at \(line), phase \(host.phase), \(host.problem ?? "no problem")")
            throw DoorFailure.unexpected
        }
        func signal(_ word: String) { FileHandle.standardOutput.write(Data((word + "\n").utf8)) }
        func command(_ word: String) async throws {
            let value = await withCheckedContinuation { done in
                DispatchQueue.global().async { done.resume(returning: readLine()) }
            }
            try check(value == word)
        }
        var active = true, chosen = false, screen = false
        var actions = [String]()
        func prepare(choose: Bool = true, closeOnConfirm: Bool = false) -> Bool {
            actions = []
            return PairedApps.prepare(current: { active }, checked: { chosen },
                choose: { actions.append("choose"); chosen = choose },
                screen: { screen },
                permissions: { actions.append("permissions") },
                confirm: { actions.append("confirm"); active = !closeOnConfirm; return true })
        }
        try check(!prepare(choose: false) && actions == ["choose"])
        try check(!prepare() && actions == ["choose", "permissions"])
        try check(!prepare() && actions == ["permissions"])
        screen = true
        try check(prepare() && actions == ["confirm"])
        try check(!prepare(closeOnConfirm: true) && actions == ["confirm"])
        try check(!prepare() && actions.isEmpty)
        try check(DoorEnd(DoorFailure.handshake(429)).delay(attempt: 0) >= .seconds(60))
        try check(DoorEnd(DoorFailure.closed(1006)) == .retry)
        try check(DoorEnd(DoorFailure.handshake(409)) == .retry)
        try check(DoorEnd(DoorFailure.closed(4002)) == .replaced)
        try check(DoorEnd.retry.delay(attempt: 10) <= .seconds(30))
        try check(await store.loads == 0 && host.phase == .idle)
        let inaccessible = MemoryPairs()
        if let pair = await store.pair { try await inaccessible.add(pair) }
        for apps in [false, true] {
            host.startDoor(site: site, id: "unmatched", store: inaccessible, apps: apps ? TrialApps() : nil, folder: folder)
            try await wait { host.phase == .idle }
            try check(host.pairingRetry?.apps == apps && host.pairingRetry?.site == site)
            try check(host.problem?.contains("Try Again") == true)
            try check(await inaccessible.pair?.id == id)
        }
        let tree = String(repeating: "a", count: 40)
        guard let local = HostSource(info: ["QooSource": tree, "QooSourceTime": 123]) else {
            throw DoorFailure.unexpected
        }
        try check(local.header == tree + " 123")
        try check(HostSource(info: ["QooSource": tree, "QooSourceTime": true]) == nil)
        try check(HostSource(info: ["QooSource": tree]) == nil && HostSource(info: nil) == nil)
        try check(HostSource(tree.uppercased() + " 124")?.isNewer(than: local) == false)
        try check(HostSource(tree + " 999999999999") != nil && HostSource(tree + " 0") != nil)
        for invalid in ["", tree, tree + "  124", tree + " ", tree + " 1234567890123", tree + " ١",
                        tree + "\t124", tree + " +1", tree + " 1 ", tree + " 1, " + tree + " 2",
                        String(tree.dropLast()) + " 124", String(tree.dropLast()) + "z 124"] {
            try check(HostSource(invalid) == nil)
        }
        signal("paired")
        var presses = 0
        let ends = ["stop", "quit", "lock", "sleep"]
        let endings = ends + ends.map { "apps-" + $0 }
        for mode in endings + ["waiting", "apps-preparing", "partial", "blocked", "blocked-sleep",
                               "viewer", "apps", "brief", "replace", "refused", "limited", "remove"] {
            try await command(mode)
            // The loopback door varies its 101 header across the existing
            // sessions. An unstamped build must omit the request header.
            host.source = mode == "apps-quit" ? nil : local
            let offered = mode == "stop" || mode == "apps-stop"
            let apps = mode.hasPrefix("apps-") || ["apps", "brief"].contains(mode) ? TrialApps() : nil
            apps?.hold = mode == "apps-preparing"
            var stages = [TrialStage]()
            host.progress = { stages.append($0) }
            host.startDoor(site: site, id: id, store: store, apps: apps, folder: folder)
            try check(host.pairingRetry == nil)
            presses += 1
            if mode == "limited" {
                try await wait { host.problem?.contains("minute") == true }
                host.stop()
            } else if mode != "refused" {
                try await wait { host.phase == .waiting }
                try check(host.updatePage(site: site, id: id) == (offered ? site.approvalPage : nil))
                try check(host.updatePage(site: DoorSite("https://other.example"), id: id) == nil)
                try check(host.updatePage(site: site, id: "other") == nil)
                try check(host.doorOrigin == site.origin && host.viewer == nil && !host.allowInput)
                do {
                    let fd = try Local(folder: folder).connectViewer()
                    close(fd)
                    throw DoorFailure.unexpected
                } catch let error as LocalError { try check(error.viewerMessage != nil) }
                signal("waiting")
                if mode == "waiting" {
                    try await command("stop")
                    host.stop()
                } else if mode == "apps-preparing" {
                    try await wait { host.phase == .preparing }
                    signal("preparing")
                    try await command("stop")
                    host.stop()
                } else if endings.contains(mode) || mode == "partial" || mode.hasPrefix("blocked") {
                    try await wait { apps == nil ? host.phase == .sharing : host.canEnableInput }
                    signal(apps == nil ? "sharing" : "connected")
                    try await command("end")
                    guard let peer = fixturePeer else { throw DoorFailure.unexpected }
                    if mode.hasPrefix("blocked") {
                        // Fill every buffer while the gate has stopped reading.
                        try peer.send(.icon(Data(repeating: 1, count: 16 * 1024 * 1024)), id: 1)
                        try await Task.sleep(for: .milliseconds(200))
                    }
                    // Queue a picture on the same main actor turn as Stop.
                    // Neither this nor a late callback may reach the viewer.
                    let payload = mode == "partial" ? Data(repeating: 1, count: 4 * 1024 * 1024) : Data([0, 0, 1, 0x41])
                    let picture = Picture(number: 3, geometry: 1, serial: 0, width: 320, height: 240,
                        pointsWide: 320, pointsHigh: 240, captured: 777, key: false, annexB: payload)
                    try peer.send(.picture(picture), id: 1)
                    // Leave a large picture partway through the private socket.
                    if mode == "partial" { fixtureOutput?.flush() }
                    let began = ContinuousClock.now
                    switch mode.split(separator: "-").last {
                    case "lock": host.stopListener(.locked)
                    case "sleep": host.stopListener(.unknown, sleep: true)
                    default: host.stop() // Stop Sharing and applicationShouldTerminate
                    }
                    try check(peer.ended && !host.allowInput)
                    try check(try !peer.send(.picture(picture), id: 1))
                    try await wait { host.phase == .idle }
                    let elapsed = began.duration(to: .now)
                    try check(elapsed < .milliseconds(mode.hasSuffix("sleep") ? 600 : 1400))
                    if mode.hasPrefix("blocked") {
                        try check(elapsed >= .milliseconds(mode == "blocked" ? 750 : 150))
                        diagnostic("\(mode) returned after \(elapsed)")
                    }
                } else if apps != nil {
                    try await wait { host.canEnableInput }
                    host.setAllowInput(true)
                    try check(host.allowInput)
                    signal("connected")
                    try await wait { host.phase == .waiting }
                    try check(!host.allowInput && host.viewer == nil)
                    host.stopListener()
                } else {
                    try await wait { host.phase == .sharing }
                    try check(!host.canEnableInput && host.viewer == "demo")
                    signal("sharing")
                    if mode == "viewer" {
                        try await wait { host.phase == .waiting }
                        try check(host.viewer == nil && host.selection == nil && !host.allowInput)
                        signal("waiting")
                        try await wait { host.phase == .sharing }
                        signal("sharing")
                    }
                    if mode == "replace" {
                        try await command("replace")
                        guard let pair = await store.pair else { throw DoorFailure.unexpected }
                        let replacement = try await DoorLink.connect(pair)
                        defer { replacement.close() }
                        try await wait { host.phase == .idle }
                        try check(host.problem?.contains("elsewhere") == true)
                        signal("replaced")
                        // The new connection must still own the viewer socket.
                        let message = try await replacement.read()
                        try check(message == Data([42]))
                        try await replacement.write(message)
                        try await command("release")
                    }
                }
            }
            try await wait { host.phase == .idle }
            try check(host.doorOrigin == nil && host.viewer == nil && host.selection == nil && !host.allowInput)
            try check(host.updatePage(site: site, id: id) == (offered ? site.approvalPage : nil))
            if apps != nil { try check(stages.isEmpty) }
            if mode == "stop" {
                try check(stages.first == .starting && stages.contains(.waiting)
                    && stages.contains(.sharing) && stages.last == .ended)
            }
            if mode == "refused" { try check(stages == [.starting, .shareFailed]) }
            try check(await store.loads == presses)
            if mode == "refused" { try check(host.problem?.contains("Tailscale") == true) }
            if mode == "remove" {
                try check(await store.pair == nil && host.problem?.contains("forgot") == true)
            } else {
                try check(await store.identifier(for: site) == id)
            }
            signal("ended")
        }
    }
}
