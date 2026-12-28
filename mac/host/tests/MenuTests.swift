import Foundation

// Only temporary sockets and synthetic protocol messages. Never send SHOW to a picker,
// initialize NSApplication, inspect windows or request a privacy grant.
@main @MainActor struct MenuTests {
    static func check(_ test: Bool, line: Int = #line) throws {
        if !test { throw VideoError("Menu check failed at line \(line)") }
    }

    static func wait(_ ready: () -> Bool, line: Int = #line) async throws {
        for _ in 0..<500 {
            if ready() { return }
            try await Task.sleep(for: .milliseconds(10))
        }
        throw VideoError("Menu timeout at line \(line)")
    }

    static func main() async {
        do {
            if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--check-identity" {
                try checkIdentity(URL(fileURLWithPath: CommandLine.arguments[2]))
            } else {
                #if QOO_FOREGROUND
                try await foregroundChecks()
                #else
                try await run()
                #endif
            }
        }
        catch { diagnostic(String(describing: error)); exit(1) }
    }

    static func locationChecks() throws {
        let home = URL(filePath: "/test-home", directoryHint: .isDirectory)
        let personal = "/test-home/Applications/Qoo Mac Host.app"
        let shared = "/Applications/Qoo Mac Host.app"
        func hint(_ path: String, other: String? = nil) -> HostLocation? {
            HostLocation.hint(running: URL(filePath: path), home: home) { $0.path == other }
        }
        try check(hint(personal) == nil && hint(shared) == nil)
        try check(hint(personal, other: shared) == .personal)
        try check(hint(shared, other: personal) == .shared)
        try check(hint("/Applications/Utilities/Qoo Mac Host.app") == nil)
        for folder in ["/test-home/Downloads", "/Applications-old", "/test-home/Applications/../Downloads",
                       "/temporary/AppTranslocation/example/d", "/other/Applications"] {
            try check(hint(folder + "/Qoo Mac Host.app", other: shared) == .outside)
        }
        print("PASS running copy in either Applications folder, two copies, downloads and temporary paths")
    }

    static func signerChecks() throws {
        let a = Data(repeating: 1, count: 20), b = Data(repeating: 2, count: 20)
        let team = "fixture-team"
        let signer = BuildAccess.Signer(identifier: "host", team: team)
        let renewed = BuildAccess.Signer(identifier: "host", team: team)
        try check(signer != nil && renewed != nil)
        try check(BuildAccess.Signer(identifier: nil, team: team) == nil)
        try check(BuildAccess.Signer(identifier: "host", team: "") == nil)
        try check(BuildAccess.Signer(identifier: "host\0", team: team) == nil)

        var first = BuildAccess(hash: a, signer: signer, previous: nil)
        first.observe(AccessReport(screen: true, control: true))
        try check(first.record?.count == a.count + 32 + 1)
        try check(first.record?.range(of: Data(team.utf8)) == nil)
        let same = BuildAccess(hash: a, signer: signer, previous: first.record)
        try check(!same.needsNotice && same.record == first.record)

        // Only the routine notice goes away. A real failure still gets help.
        var update = BuildAccess(hash: b, signer: renewed, previous: first.record)
        try check(!update.needsNotice && update.record != nil)
        update.observe(AccessReport(screen: false, control: true))
        let again = BuildAccess(hash: b, signer: renewed, previous: update.record)
        try check(!again.needsNotice && again.changedSinceSuccess(.screen) && !again.changedSinceSuccess(.control))
        let next = BuildAccess(hash: Data([3]), signer: renewed, previous: again.record)
        try check(!next.needsNotice && next.changedSinceSuccess(.screen) && next.changedSinceSuccess(.control))

        for other in [nil, BuildAccess.Signer(identifier: "host", team: "other"),
                      BuildAccess.Signer(identifier: "different", team: team)] {
            let changed = BuildAccess(hash: b, signer: other, previous: first.record)
            try check(changed.needsNotice && changed.record == nil && changed.changedSinceSuccess(.screen))
        }
        // An ad hoc or legacy record has no evidence about the previous signer.
        let legacy = a + Data([3])
        var transition = BuildAccess(hash: b, signer: signer, previous: legacy)
        try check(transition.needsNotice && transition.record == nil)
        transition.acknowledge()
        try check(!BuildAccess(hash: a, signer: renewed, previous: transition.record).needsNotice)
        let upgraded = BuildAccess(hash: a, signer: signer, previous: legacy)
        try check(!upgraded.needsNotice && upgraded.record == first.record)
        let unknown = BuildAccess(hash: a, previous: first.record)
        try check(unknown.record == legacy)
        try check(BuildAccess(hash: b, signer: signer, previous: unknown.record).needsNotice)
        try check(BuildAccess(hash: b, signer: signer, previous: a + Data([0x83])).needsNotice)
        print("PASS verified signer continuity, changed and unknown identities, legacy records and access help")
    }

    static func guideChecks() throws {
        try signerChecks()
        let full = AccessReport(screen: true, control: true)
        let view = AccessReport(screen: true, control: false)
        let missing = AccessReport(screen: false, control: true)
        let a = Data(repeating: 1, count: 20), b = Data(repeating: 2, count: 20)
        var first = BuildAccess(hash: a, previous: nil)
        first.observe(view)
        try check(!first.needsNotice && first.record == a + Data([1]))
        let same = BuildAccess(hash: a, previous: first.record)
        try check(!same.needsNotice && !same.changedSinceSuccess(.screen))
        var update = BuildAccess(hash: b, previous: first.record)
        try check(update.needsNotice && update.record == nil)
        try check(update.changedSinceSuccess(.screen) && !update.changedSinceSuccess(.control))
        update.observe(missing)
        try check(update.record == nil && update.changedSinceSuccess(.screen))
        update.acknowledge()
        try check(!update.needsNotice && update.record == b + Data([6]))
        var relaunched = BuildAccess(hash: b, previous: update.record)
        try check(!relaunched.needsNotice && relaunched.changedSinceSuccess(.screen))
        try check(!relaunched.changedSinceSuccess(.control))
        var next = BuildAccess(hash: Data(repeating: 3, count: 20), previous: relaunched.record)
        try check(next.needsNotice && next.changedSinceSuccess(.screen) && next.changedSinceSuccess(.control))
        next.acknowledge()
        next.observe(view)
        try check(!next.changedSinceSuccess(.screen) && next.changedSinceSuccess(.control))
        try check(next.record?.last == 9)
        relaunched.observe(view)
        relaunched.observe(missing)
        try check(!relaunched.changedSinceSuccess(.screen) && relaunched.record == b + Data([3]))
        let restored = BuildAccess(hash: b, previous: relaunched.record)
        try check(!restored.changedSinceSuccess(.screen) && !restored.changedSinceSuccess(.control))
        try check(!BuildAccess(hash: b, previous: Data([1, 255])).needsNotice)
        print("PASS build change, per-access evidence, same build, deferred notice and successful recheck")
        let old = OperatingSystemVersion(majorVersion: 15, minorVersion: 2, patchVersion: 0)
        let current = OperatingSystemVersion(majorVersion: 27, minorVersion: 2, patchVersion: 1)
        let split = OperatingSystemVersion(majorVersion: 27, minorVersion: 3, patchVersion: 0)
        try check(missing.status(.screen, os: current) == "Needed")
        try check(view.status(.control, os: current) == "Needed")
        try check(view.status(.control, os: split) == "Check")
        try check(full.status(.control, os: current) == "On")
        try check(AccessKind.control.title(old) == "Accessibility")
        try check(AccessKind.control.title(current) == "Device Control and Data Access")
        try check(AccessKind.screen.settings(current).query == "Privacy_ScreenCapture")
        try check(AccessKind.control.settings(current).query == "Privacy_Accessibility")
        try check(AccessKind.control.settings(split).query == nil && AccessReport.usesAppList(split))
        let unpaired = HostState(pairing: true, count: 2, access: full)
        try check(!unpaired.canStart && !unpaired.canStartApps)
        try check(unpaired.oneReason.contains("Connect") && unpaired.siteRows.isEmpty)
        var pending = HostState(pairing: true, origin: "https://qoo.example", count: 2)
        try check(pending.appsReason == "Checking access on this Mac…" && !pending.canStartApps)
        pending.checkingSite = true
        try check(!pending.canEditSite && !pending.canStart && pending.siteRows == [.address, .actions])
        try check(!HostState(pairing: true, origin: "https://qoo.example", access: full).canStartApps)
        for phase in Sharing.Phase.allCases {
            for sharingApps in [false, true] {
                var state = HostState(phase: phase, pairing: true, origin: "https://qoo.example",
                                      sharingApps: sharingApps, count: 2, hasTextEdit: true,
                                      connected: true, access: full)
                try check(state.sections == [.state, .share, .apps, .typing, .access])
                try check(state.siteRows == [.address, .actions])
                try check(state.canEditSite == (phase == .idle))
                try check(state.menu == [.state, .open, .one, .apps, .stop, .more, .quit])
                try check(state.more == [.check, .report, .awake, .one, .apps, .launch, .account, .viewer, .selection])
                try check(state.canType == (sharingApps && phase == .connected))
                try check(state.canStartApps == (phase == .idle))
                try check(state.canStop == (phase != .idle && phase != .stopping))
                if !sharingApps && phase != .idle { try check(state.typingReason.contains("looking only")) }
                state.access = view
                try check(!state.canType)
                state.access = missing
                try check(!state.canStartApps)
                state.access = full
                state.hasTextEdit = false
                try check(!state.canType)
                state.ssh = true
                state.automatic = true
                if phase != .idle { try check(state.title.contains("SSH on launch")) }
            }
        }
        print("PASS fixed window and menu order for every phase, SSH launch, view-only and access guidance")
    }

    static func run() async throws {
        try locationChecks()
        try guideChecks()
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("qoo-" + UUID().uuidString.prefix(8))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: folder) }
        let socket = folder.appendingPathComponent("s").path
        try await documentChecks()
        try await inputChecks()
        try await windowChecks()
        try await historyChecks(folder: folder)
        try await appChecks(folder: folder.path)
        let local = try Local(folder: folder.path)
        let host = Sharing()
        try check(host.phase == .idle && !FileManager.default.fileExists(atPath: socket))
        host.start(folder: folder.path)
        host.stop()
        try await wait { host.phase == .idle }
        try check(!FileManager.default.fileExists(atPath: socket))
        host.start(folder: folder.path)
        try await wait { host.phase == .waiting || host.problem != nil }
        if let problem = host.problem { throw VideoError(problem) }
        let second = Sharing()
        second.start(folder: folder.path)
        try await wait { second.phase == .idle }
        try check(second.problem != nil && host.phase == .waiting)
        host.stop()
        try await wait { host.phase == .idle }
        try check(!FileManager.default.fileExists(atPath: socket))
        print("PASS explicit start, busy session, cancel during startup and wait, lock and socket cleanup")

        var acquired = 0
        var released = 0
        host.holdDisplay = {
            acquired += 1
            return { released += 1 }
        }
        try check(!host.keepAwake)
        host.setKeepAwake(true)
        for round in 0..<4 {
            host.start(folder: folder.path)
            try await wait { host.phase == .waiting }
            try check(acquired == released)
            let fd = try local.connectViewer()
            let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
            if round == 0 {
                // No main-queue callback can have run since connect.
                host.stop()
            } else {
                try await wait { host.phase == .connected }
                try check(!FileManager.default.fileExists(atPath: socket))
                var body = Body()
                body.put(UInt32(0x514d4143))
                body.put(UInt16(1))
                body.put(UInt16(0))
                try body.string("  qoo\n\t\u{202e}test ")
                try body.float(0)
                try body.float(0)
                try body.float(1)
                body.byte(1)
                body.byte(1)
                try file.write(contentsOf: Packet(kind: 0x101, id: 0, body: body.data).framed())
                try await wait { host.viewer != nil }
                host.setAllowInput(true)
                try check(!host.allowInput)
                try check(host.viewer == "qootest" && host.selection == nil)
                try check(acquired == released + 1)
                if round == 1 {
                    host.setKeepAwake(false)
                    try check(acquired == released)
                    host.setKeepAwake(true)
                    try check(acquired == released + 1)
                    try file.close()
                } else if round == 2 {
                    host.stop()
                    host.stop()
                } else {
                    try file.write(contentsOf: Packet(kind: 0x102, id: 0, body: Data([0, 0, 0])).framed())
                }
            }
            try await wait { host.phase == .idle }
            if round == 2 {
                let data = try file.readToEnd() ?? Data()
                var kinds = [UInt16]()
                var reader = Framer()
                try reader.feed(data) { packet in kinds.append(packet.kind); return true }
                try reader.finish()
                try check(kinds == [1, 3, 2])
            }
            try check(acquired == released)
            try? file.close()
            try check(host.viewer == nil && host.selection == nil)
            try check(!FileManager.default.fileExists(atPath: socket))
        }
        try check(acquired == 4 && released == 4)
        print("PASS simulated display hold only from HELLO through disconnect, disable or Stop")
        try check(Sharing.label(String(repeating: "a", count: 256)).count == 64)
        try check(Sharing.label("\n") == "Unknown")
        print("PASS connect vs Stop, bounded viewer label, disconnect, Stop with BYE and fresh sessions")

        let pipe = Pipe()
        let fd = pipe.fileHandleForWriting.fileDescriptor
        try check(fcntl(fd, F_SETFL, O_NONBLOCK) == 0)
        let pending = DispatchGroup()
        let output = Output(fd: fd, pending: pending)
        var results = [Int32]()
        output.completed = { results.append($0) }
        try output.write(Data(repeating: 1, count: 4 * 1024 * 1024))
        try await wait {
            var event = pollfd(fd: pipe.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
            return poll(&event, 1, 0) == 1
        }
        output.discardPictures()
        output.finish(0)
        try await wait { pending.wait(timeout: .now()) == .success }
        try check(results == [1])
        do {
            try output.write(Data([1]))
            throw VideoError("Accepted a late frame")
        } catch let error as VideoError where String(describing: error).contains("Viewer stalled") {}
        print("PASS partial picture cancelled, writer retired once, late frame refused")
    }
}
