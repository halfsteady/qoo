import AppKit
@preconcurrency import ScreenCaptureKit

extension WindowCapture: WindowStream {}

@MainActor final class MacWindows: WindowSource {
    private let library: AppLibrary
    private var current = [UInt32: SCWindow]()
    private var owners = [WindowOwner: SharedApp]()

    init(library: AppLibrary) { self.library = library }

    var authorized: Bool { CGPreflightScreenCaptureAccess() }

    // Match the actual running process as well as the selected bundle on disk.
    private func owner(_ app: SharedApp, id: UInt32, pid: pid_t) -> WindowOwner? {
        guard let process = NSRunningApplication(processIdentifier: pid),
              !process.isTerminated, process.bundleIdentifier == app.bundle,
              process.bundleURL?.resolvingSymlinksInPath().path == app.path,
              let launch = process.launchDate, app.matchesProcess(pid) else { return nil }
        return WindowOwner(app: id, pid: pid, launched: launch)
    }

    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Bool) {
        try Task.checkCancellation()
        guard authorized else { throw VideoError("Screen Recording unavailable") }
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        try Task.checkCancellation()
        guard authorized else { throw VideoError("Screen Recording unavailable") }
        var selected = [pid_t: WindowOwner]()
        var verified = [WindowOwner: SharedApp]()
        for app in content.applications {
            guard let (id, choice) = apps.first(where: { $0.value.bundle == app.bundleIdentifier }),
                  library.permits(choice),
                  let who = owner(choice, id: id, pid: app.processID) else { continue }
            selected[app.processID] = who
            verified[who] = choice
        }
        var found = [UInt32: SCWindow]()
        var rows = [ListedWindow]()
        var omitted = false
        for window in content.windows {
            guard let app = window.owningApplication, let who = selected[app.processID],
                  let choice = verified[who], app.bundleIdentifier == choice.bundle else { continue }
            // Leave panels and transient overlays without a known parent local.
            guard window.windowLayer == 0 else {
                if window.isOnScreen { omitted = true }
                continue
            }
            let info = WindowInfo(points: window.frame.size, title: window.title ?? choice.name)
            guard info.valid else { continue }
            found[window.windowID] = window
            rows.append(ListedWindow(number: window.windowID, owner: who, info: info))
        }
        // Optional read-only metadata for the selected processes. Keep app
        // messaging off the UI thread, and SCWindow objects on it.
        if !rows.isEmpty, AXIsProcessTrusted() {
            let pids = Set(rows.map { $0.owner.pid })
            let evidence = await withTaskGroup(of: [WindowEvidence].self) { group in
                for pid in pids { group.addTask { WindowEvidence.read(pid) } }
                var evidence = [WindowEvidence]()
                for await items in group { evidence += items }
                return evidence
            }
            try Task.checkCancellation()
            guard authorized else { throw VideoError("Screen Recording unavailable") }
            let frames = found.mapValues(\.frame)
            if WindowEvidence.resolve(evidence, frames: frames, rows: &rows) { omitted = true }
            verified = verified.filter { who, app in
                library.permits(app) && owner(app, id: who.app, pid: who.pid) == who
            }
            rows.removeAll { verified[$0.owner] == nil }
        }
        current = found
        owners = verified
        return (rows, omitted)
    }

    func attach(_ window: ListedWindow, session: WindowSession,
                failed: @escaping () -> Void) throws -> any WindowStream {
        guard authorized, let selected = current[window.number], let app = owners[window.owner],
              selected.owningApplication?.processID == window.owner.pid,
              library.permits(app), owner(app, id: window.owner.app, pid: window.owner.pid) == window.owner
        else { throw VideoError("Window owner changed") }
        let filter = SCContentFilter(desktopIndependentWindow: selected)
        return WindowCapture(filter: filter, window: selected, session: session) { _ in failed() }
    }
}
