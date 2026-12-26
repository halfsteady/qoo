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

    static func guideChecks() throws {
        let full = AccessReport(screen: true, control: true)
        let view = AccessReport(screen: true, control: false)
        let missing = AccessReport(screen: false, control: true)
        try check(full.showOnLaunch(first: true, usedControl: false))
        try check(!full.showOnLaunch(first: false, usedControl: true))
        try check(!view.showOnLaunch(first: false, usedControl: false))
        try check(view.showOnLaunch(first: false, usedControl: true))
        try check(missing.showOnLaunch(first: false, usedControl: true))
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
        let host = Sharing()
        try check(host.headline(chosen: false, access: nil, status: host.inputStatus).contains("Add Apps"))
        try check(host.headline(chosen: true, access: full, status: host.inputStatus).contains("Start App Sharing"))
        try check(host.headline(chosen: true, access: missing, status: host.inputStatus).contains("Permissions"))
        print("PASS simulated first run, view-only, lost grants, Settings labels and menu guidance")
    }

    static func run() async throws {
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
